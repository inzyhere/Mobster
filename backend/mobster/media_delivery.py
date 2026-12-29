"""Private Neon media delivery for feed items that have passed every publication gate.

The bucket stays private. This adapter issues short-lived inline GET URLs only
after checking the asset lifecycle, the exact feed-post attachment, and the
current object-version fingerprint against the version scanned and finalized by the worker.
"""
from __future__ import annotations

import re
import time
import uuid
from urllib.parse import urlsplit
from .music_offline_policy import listener_downloads_enabled, LISTENER_CONDITION


_ASSET_LOOKUP = """SELECT u.storage_object_key, u.object_version, u.verified_sha256,
                          c.mime_type, c.media_type
                   FROM fluxhub_upload_session u
                   JOIN content_item c ON c.content_id = u.content_id
                   WHERE c.content_id = %s
                     AND c.source_type = 'catalogue_asset'
                     AND u.creator_account_id = c.creator_account_id
                     AND u.state = 'verified'
                     AND c.publication_state = 'published'
                     AND c.rights_state = 'cleared'
                     AND c.moderation_state = 'approved'
                     AND c.safety_state IN ('clean','unscanned')
                     AND c.availability_state = 'available'
                     AND c.deleted_at IS NULL
                     AND c.media_type IN ('image','video','audio')
                     AND EXISTS (
                       SELECT 1 FROM fluxhub_account owner
                       WHERE owner.account_id = c.creator_account_id
                         AND owner.account_status = 'active'
                     )
                     AND (
                       ( %s = 'catalogue_asset' AND c.visibility = 'public' AND c.post_job IS NULL
                         AND %s::uuid = c.content_id )
                       OR
                       ( %s = 'social_post' AND EXISTS (
                           SELECT 1
                           FROM social_post sp
                           JOIN content_item p ON p.content_id = sp.post_id
                           JOIN fluxhub_account owner ON owner.account_id = p.creator_account_id
                             AND owner.account_status = 'active'
                           WHERE sp.post_id = %s
                             AND (sp.attachment_content_id = c.content_id OR c.content_id=ANY(sp.extra_image_ids))
                             AND mobster_gallery_ready(sp.creator_account_id,sp.extra_image_ids)
                             AND sp.publication_state = 'published'
                             AND sp.visibility IN ('public','followers')
                             AND p.source_type = 'social_post'
                             AND p.publication_state = 'published'
                             AND p.moderation_state = 'approved'
                             AND p.rights_state = 'cleared'
                             AND sp.creator_account_id = c.creator_account_id
                             AND p.creator_account_id = sp.creator_account_id
                             AND p.safety_state IN ('clean','unscanned')
                             AND p.availability_state = 'available'
                             AND p.deleted_at IS NULL
                             AND (%s::uuid IS NULL OR NOT EXISTS (
                               SELECT 1 FROM account_block b
                               WHERE (b.blocker_account_id = %s::uuid
                                      AND b.blocked_account_id = p.creator_account_id)
                                  OR (b.blocker_account_id = p.creator_account_id
                                      AND b.blocked_account_id = %s::uuid)
                             ))
                             AND (
                               (sp.visibility = 'public' AND p.visibility = 'public' AND c.visibility = 'public')
                               OR
                               (sp.visibility = 'followers' AND p.visibility = 'unlisted'
                                AND %s::uuid IS NOT NULL
                                AND EXISTS (
                                  SELECT 1 FROM account_follow f
                                  WHERE f.follower_account_id = %s::uuid
                                    AND f.followed_account_id = p.creator_account_id
                                ))
                             )
                       ))
                     )
                     AND (%s::uuid IS NULL OR NOT EXISTS (
                         SELECT 1 FROM account_block b
                         WHERE (b.blocker_account_id = %s::uuid AND b.blocked_account_id = c.creator_account_id)
                            OR (b.blocked_account_id = %s::uuid AND b.blocker_account_id = c.creator_account_id)
                     ))"""


_POSTER_NOT_LOADED = object()


class NeonMediaDeliveryAdapter:
    _MEDIA_TYPES = {"image", "video", "audio"}
    from .public_media_policy import MEDIA as _PUBLIC_MEDIA
    _SAFE_MIME_TYPES = _PUBLIC_MEDIA | {"image/bmp", "application/ogg"}

    def __init__(self, storage):
        if storage is None or not callable(getattr(storage, "create_media_url", None)):
            raise ValueError("configured Neon media storage is required")
        if not callable(getattr(storage, "get_object_version", None)):
            raise ValueError("storage adapter must expose object version inspection")
        self.storage = storage

    def resolve_published_asset(
        self, connection, content_id, *, purpose: str, expires_in_seconds: int,
        feed_item=None, account_id=None,
    ) -> str | dict | list | None:
        if purpose not in {"media", "download", "thumbnail", "renditions", "hls"}:
            return None
        if isinstance(feed_item, dict) and feed_item.get("sourceType") == "profile_avatar" and purpose != "media":
            return None
        if purpose in {"renditions", "hls"} and (
            not isinstance(feed_item, dict) or feed_item.get("mediaType") != "video"
        ):
            return None
        if purpose == "thumbnail" and (not isinstance(feed_item, dict) or feed_item.get("mediaType") not in {"video", "audio"}):
            return None
        if purpose in {"renditions", "hls"} and account_id is None:
            return None
        verified = self._verified_asset(
            connection, content_id, feed_item, account_id, download=purpose == "download",
        )
        if verified is None:
            return None
        return self._issue_verified_url(
            connection, verified, purpose, expires_in_seconds, feed_item, account_id,
        )

    def resolve_feed_asset_urls(
        self, connection, content_id, *, purposes, expires_in_seconds: int,
        feed_item=None, account_id=None,
    ) -> dict:
        """Authorize and inspect a single feed item once for its inline URLs.

        Never share verification across items, viewers or requests. Download and
        other grants continue through their dedicated authorization paths.
        """
        if not isinstance(feed_item, dict):
            return {}
        requested = tuple(dict.fromkeys(purposes))
        if any(purpose not in {"media", "thumbnail"} for purpose in requested):
            raise ValueError("invalid inline feed purpose")
        requested = tuple(purpose for purpose in requested
                          if purpose != "thumbnail" or feed_item.get("mediaType") in {"video", "audio"})
        if not requested:
            return {}
        verified = self._verified_asset(connection, content_id, feed_item, account_id)
        if verified is None:
            return {}
        from .private_media_gateway import protected_asset
        protected=protected_asset(connection,verified[0])
        return {
            purpose: self._issue_verified_url(
                connection, verified, purpose, expires_in_seconds, feed_item, account_id, protected=protected,
            )
            for purpose in requested
        }

    def resolve_feed_page_urls(self, connection, requests, *, expires_in_seconds, account_id=None):
        """Batch only DB authorization, never storage verification or signed URLs.

        Requests are indexed by their original page position, not asset ID:
        one asset can occur in multiple distinct post authorization contexts.
        Use bounded groups to limit time between authorization and signing.
        """
        if len(requests) > 50:
            raise ValueError("too many inline feed items")
        indices = [entry[0] for entry in requests]
        if any(type(i) is not int or not 0 <= i < 50 for i in indices) or len(set(indices)) != len(indices):
            raise ValueError("invalid inline feed positions")
        output = {}
        for start in range(0, len(requests), 8):
            contexts, entries = [], {}
            for index, content_id, item, purposes in requests[start:start + 8]:
                if not isinstance(item, dict) or item.get("sourceType") not in {"catalogue_asset", "social_post"}:
                    continue
                if item.get("mediaType") not in self._MEDIA_TYPES:
                    continue
                try:
                    asset = str(uuid.UUID(str(content_id)))
                    post = str(uuid.UUID(str(item.get("contentId"))))
                except (ValueError, TypeError, AttributeError):
                    continue
                requested = tuple(dict.fromkeys(purposes))
                if any(p not in {"media", "thumbnail"} for p in requested):
                    raise ValueError("invalid inline feed purpose")
                requested = tuple(p for p in requested if p != "thumbnail" or item["mediaType"] in {"video", "audio"})
                if not requested:
                    continue
                contexts.append((index, asset, post, item["sourceType"]))
                entries[index] = (asset, item, requested)
            if not contexts:
                continue
            # Bind each occurrence to the same authoritative predicate used by
            # single-item grants. All values are typed parameters, never SQL text.
            args = [v for context in contexts for v in context]
            rows = ", ".join(["(%s::int,%s::uuid,%s::uuid,%s::text)"] * len(contexts))
            bindings = iter(("r.asset", "r.source", "r.asset", "r.source", "r.post",
                             *("viewer.id",) * 8))
            lookup = re.sub(r"%s", lambda _: next(bindings), _ASSET_LOOKUP)
            poster_positions = [index for index, (_, _, purposes) in entries.items()
                                if "thumbnail" in purposes]
            projection, join, params = "", "", (*args, account_id)
            if poster_positions:
                from .video_thumbnail import POSTER_LOOKUP
                from .custom_video_thumbnail import GATE as CUSTOM_POSTER_GATE
                poster_bindings = iter(("r.asset", "verified.verified_sha256"))
                poster_lookup = re.sub(r"%s", lambda _: next(poster_bindings), POSTER_LOOKUP)
                projection = (", poster.thumbnail_sha256, poster.object_version, "
                              "CASE WHEN verified.media_type IN ('video','audio') THEN EXISTS(SELECT 1"
                              + CUSTOM_POSTER_GATE.replace("%s", "r.asset", 1) + ") ELSE FALSE END")
                join = (" LEFT JOIN LATERAL (" + poster_lookup +
                        " AND r.idx=ANY(%s::int[]) AND verified.media_type='video') poster ON true")
                params += (poster_positions,)
            with connection.cursor() as cur:
                cur.execute("WITH requests(idx,asset,post,source) AS (VALUES " + rows +
                            "), viewer(id) AS (VALUES (%s::uuid)) "
                            "SELECT r.idx, verified.*" + projection + " FROM requests r CROSS JOIN viewer "
                            "CROSS JOIN LATERAL (" + lookup + ") verified" + join + " ORDER BY r.idx",
                            params)
                authorized = cur.fetchall()
            from .private_media_gateway import protected_assets
            protected=protected_assets(connection,[entries[index][0] for index,*_ in authorized])
            for index, *row in authorized:
                asset, item, purposes = entries[index]
                poster_row = row[5:7] if poster_positions else None
                custom_present = len(row) > 7 and row[7] is True
                verified = self._verify_asset_row(asset, item, row[:5])
                if verified is not None:
                    output[index] = {
                        purpose: self._issue_verified_url(connection, verified, purpose,
                                                         expires_in_seconds, item, account_id,
                                                         poster_row=poster_row, custom_present=custom_present,
                                                         protected=asset in protected)
                        for purpose in purposes
                    }
        return output

    def _verified_asset(self, connection, content_id, feed_item, account_id, *, download=False, inspect_origin=True):
        try:
            asset_id = str(uuid.UUID(str(content_id)))
        except (ValueError, TypeError, AttributeError):
            return None
        if not isinstance(feed_item, dict):
            return None
        source_type = feed_item.get("sourceType")
        if source_type == "profile_avatar":
            if download or feed_item.get("contentId") != asset_id or feed_item.get("mediaType") != "image" or not account_id:
                return None
            from .creator_assets import AVATAR_GATE
            with connection.cursor() as cur:
                cur.execute("""SELECT u.storage_object_key,u.object_version,u.verified_sha256,c.mime_type,c.media_type
                    FROM fluxhub_upload_session u JOIN content_item c
                      ON c.content_id=u.content_id AND c.creator_account_id=u.creator_account_id
                    JOIN mobster_profile_avatar av ON av.asset_id=c.content_id AND av.account_id=c.creator_account_id
                    JOIN fluxhub_account creator ON creator.account_id=c.creator_account_id AND creator.account_status='active'
                    JOIN fluxhub_account viewer ON viewer.account_id=%s AND viewer.account_status='active'
                    WHERE c.content_id=%s AND c.visibility='private' AND u.state='verified'
                      AND NOT EXISTS (SELECT 1 FROM account_block b
                        WHERE (b.blocker_account_id=viewer.account_id AND b.blocked_account_id=creator.account_id)
                           OR (b.blocked_account_id=viewer.account_id AND b.blocker_account_id=creator.account_id))
                      AND """ + AVATAR_GATE, (account_id, asset_id))
                avatar = cur.fetchone()
            return self._verify_asset_row(asset_id, feed_item, avatar, inspect_origin=inspect_origin)
        if source_type not in {"catalogue_asset", "social_post"}:
            return None
        if feed_item.get("mediaType") not in self._MEDIA_TYPES:
            return None

        # Playback clearance is not a listener download entitlement.
        if download:
            if source_type != "catalogue_asset" or feed_item.get("mediaType") != "audio":
                return None
            try:
                account_id = str(uuid.UUID(str(account_id)))
            except (ValueError, TypeError, AttributeError):
                return None
            if not callable(getattr(self.storage, "create_download_url", None)):
                return None

        download_condition = ""
        if download:
            download_condition = " AND c.creator_account_id = %s::uuid"
            if listener_downloads_enabled():
                download_condition = (
                    " AND (c.creator_account_id = %s::uuid OR " + LISTENER_CONDITION + ")"
                )
            download_condition += (" AND EXISTS (SELECT 1 FROM fluxhub_account listener "
                                   "WHERE listener.account_id=%s::uuid AND listener.account_status='active')")
        with connection.cursor() as cur:
            cur.execute(
                _ASSET_LOOKUP + download_condition,
                (asset_id, source_type, asset_id, source_type,
                 feed_item.get("contentId"), account_id, account_id,
                 account_id, account_id, account_id, account_id, account_id, account_id)
                + ((account_id, account_id) if download else ()),
            )
            row = cur.fetchone()
        return self._verify_asset_row(asset_id, feed_item, row, download=download, inspect_origin=inspect_origin)

    def _verify_asset_row(self, asset_id, feed_item, row, *, download=False, inspect_origin=True):
        if not row:
            return None
        object_key, stored_version, verified_hash, mime_type, asset_media_type = row
        version_parts = stored_version.split(":", 3) if isinstance(stored_version, str) else []
        if (not isinstance(object_key, str) or object_key != "private/fluxhub/immutable/" + asset_id + "/" + str(verified_hash)
                or len(version_parts) != 4 or version_parts[0] != "sha256"
                or not version_parts[2] or not version_parts[3]
                or not isinstance(verified_hash, str)
                or not re.fullmatch(r"[0-9a-f]{64}", verified_hash)
                or version_parts[1] != verified_hash
                or asset_media_type != feed_item.get("mediaType")):
            return None
        mime_type = (mime_type or "").lower().split(";", 1)[0].strip()
        if mime_type not in self._SAFE_MIME_TYPES:
            return None
        if download and not mime_type.startswith("audio/") and mime_type != "application/ogg":
            return None
        try:
            if inspect_origin and self.storage.get_object_version(object_key, verified_hash) != stored_version:
                return None
        except Exception:
            return None
        return asset_id, object_key, stored_version, verified_hash, mime_type, asset_media_type

    def _issue_verified_url(self, connection, verified, purpose, expires_in_seconds,
                            feed_item, account_id, *, poster_row=_POSTER_NOT_LOADED, custom_present=None, protected=None):
        asset_id, object_key, stored_version, verified_hash, mime_type, asset_media_type = verified
        download = purpose == "download"
        from .private_media_gateway import protected_asset, gateway_url
        is_protected = protected if protected is not None else protected_asset(connection, asset_id)
        if is_protected:
            # No direct provider grant (including adaptive/rendition/poster) for
            # a private or draining account. Authenticated original gateway only.
            return gateway_url(asset_id, feed_item) if purpose == "media" and account_id else None
        try:
            if purpose == "hls":
                if asset_media_type != "video" or account_id is None:
                    return None
                from .hls_delivery import ready_package
                return ready_package(connection,asset_id,verified_hash,
                    stored_version,account_id)
            if purpose == "renditions":
                if asset_media_type != "video" or account_id is None:
                    return None
                from .video_rendition import resolve_renditions
                return resolve_renditions(connection,self.storage,asset_id,verified_hash,
                    stored_version,feed_item.get("renditionQuality"))
            if purpose == "thumbnail":
                if asset_media_type not in {"video", "audio"}:
                    return None
                from .custom_video_thumbnail import url as custom_url, authorized_url
                custom = (custom_url(connection, asset_id) if custom_present is None
                          else authorized_url(asset_id) if custom_present else None)
                if custom:
                    return custom
                if asset_media_type != "video":
                    return None
                if poster_row is _POSTER_NOT_LOADED:
                    from .video_thumbnail import resolve_poster
                    url = resolve_poster(connection, self.storage, asset_id, verified_hash, expires_in_seconds)
                else:
                    from .video_thumbnail import resolve_poster_row
                    url = resolve_poster_row(self.storage, asset_id, verified_hash, expires_in_seconds, poster_row)
            elif download:
                from .public_media_policy import EXTENSIONS
                extension = "ogg" if mime_type == "application/ogg" else EXTENSIONS[mime_type]
                file_name = asset_id + "." + extension
                url, lifetime = self.storage.create_download_url(
                    object_key, file_name, mime_type, expires_in=min(expires_in_seconds, 300)
                )
                if type(lifetime) is not int or not 1 <= lifetime <= 300:
                    return None
            else:
                url, _lifetime = self.storage.create_media_url(
                    object_key, mime_type, expires_in=expires_in_seconds
                )
        except Exception:
            # Delivery is deliberately fail-closed; the feed item remains text-only.
            return None
        if not isinstance(url, str) or len(url) > 4096:
            return None
        try:
            parsed = urlsplit(url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment:
                return None
        except ValueError:
            return None
        if download:
            return {"contentId": asset_id, "downloadUrl": url, "fileName": file_name,
                    "mimeType": mime_type, "sha256": verified_hash, "expiresInSeconds": lifetime}
        return url

    def music_download_eligible_ids(self, connection, content_ids, account_id):
        """Bounded metadata-only hint. The grant path rechecks policy and object version."""
        if not account_id or not callable(getattr(self.storage, "create_download_url", None)):
            return set()
        ids = list(dict.fromkeys(str(uuid.UUID(str(v))) for v in content_ids))
        if not ids:
            return set()
        if len(ids) > 50:
            raise ValueError("too many music tracks")
        owner = str(uuid.UUID(str(account_id)))
        condition = " AND c.creator_account_id = %s::uuid"
        if listener_downloads_enabled():
            condition = " AND (c.creator_account_id = %s::uuid OR " + LISTENER_CONDITION + ")"
        with connection.cursor() as cur:
            cur.execute("""SELECT c.content_id FROM content_item c
                JOIN fluxhub_upload_session u ON u.content_id=c.content_id
                  AND u.creator_account_id=c.creator_account_id
                JOIN fluxhub_account creator ON creator.account_id=c.creator_account_id
                  AND creator.account_status='active'
                JOIN fluxhub_account listener ON listener.account_id=%s::uuid
                  AND listener.account_status='active'
                WHERE c.content_id=ANY(%s::uuid[])
                  AND c.source_type='catalogue_asset' AND c.media_type='audio'
                  AND c.visibility='public' AND c.publication_state='published'
                  AND c.rights_state='cleared' AND c.moderation_state='approved'
                  AND c.safety_state='clean' AND c.availability_state='available'
                  AND c.deleted_at IS NULL AND u.state='verified'
                  AND c.mime_type IN ('audio/mpeg','audio/mp3','audio/flac','audio/ogg','application/ogg','audio/mp4','audio/aac','audio/wav','audio/amr','audio/amr-wb')
                  AND u.verified_sha256 IS NOT NULL AND u.object_version IS NOT NULL
                  AND u.storage_object_key='private/fluxhub/immutable/' || c.content_id::text || '/' || u.verified_sha256
                  AND NOT EXISTS (SELECT 1 FROM account_block b
                      WHERE (b.blocker_account_id=%s::uuid AND b.blocked_account_id=c.creator_account_id)
                         OR (b.blocked_account_id=%s::uuid AND b.blocker_account_id=c.creator_account_id))
                """ + condition, (owner, ids, owner, owner, owner))
            return {str(row[0]) for row in cur.fetchall()}

    def resolve_music_download(self, connection, content_id, account_id):
        """Issue a separate attachment grant for authorized published native audio."""
        return self.resolve_published_asset(
            connection, content_id, purpose="download", expires_in_seconds=300,
            feed_item={"contentId": content_id, "sourceType": "catalogue_asset", "mediaType": "audio"},
            account_id=account_id)

class _PlaybackGrantScope:
    """One on-demand video response, bound to the original authorized source.

    Never retain a scope on a service, connection, or across HTTP requests.
    Existing optional derivative helpers retain their own savepoints.
    """

    _REUSE_SECONDS = 2.0

    def __init__(self, delivery, connection, asset, item, viewer):
        self._delivery = delivery
        self._connection = connection
        self._asset = asset
        self._context = {key: item.get(key) for key in ("sourceType", "contentId", "mediaType")}
        self._viewer = viewer
        self._verified = None
        self._checked_at = 0.0
        self._started = False

    def resolve_published_asset(self, connection, content_id, *, purpose,
                                expires_in_seconds, feed_item=None, account_id=None):
        if (connection is not self._connection or content_id != self._asset
                or account_id != self._viewer or not isinstance(feed_item, dict)
                or any(feed_item.get(k) != v for k, v in self._context.items())
                or purpose not in {"media", "thumbnail", "renditions", "hls"}):
            return None
        if purpose == "media":
            if self._started:
                return None
            self._started = True
            checked = time.monotonic()
            verified = self._delivery._verified_asset(
                connection, content_id, feed_item, account_id)
            if verified is None:
                return None
            url = self._delivery._issue_verified_url(
                connection, verified, purpose, expires_in_seconds, feed_item, account_id)
            if url is not None:
                self._verified, self._checked_at = verified, checked
            return url
        if self._verified is None:
            return None
        # A slow derivative or storage request must not indefinitely extend a
        # prior authorization. Refresh every gate and require the same source.
        if time.monotonic() - self._checked_at >= self._REUSE_SECONDS:
            checked = time.monotonic()
            current = self._delivery._verified_asset(
                connection, content_id, feed_item, account_id)
            if current != self._verified:
                self._verified = None
                return None
            self._checked_at = checked
        return self._delivery._issue_verified_url(
            connection, self._verified, purpose, expires_in_seconds, feed_item, account_id)


def playback_grant_scope(delivery, connection, asset, item, viewer):
    """Use the existing adapter's verification once for a local video response.

    Other adapters (including subclasses with their own policy) retain their
    existing grant API. This scope cannot issue downloads or cross-item grants.
    """
    if (type(delivery) is NeonMediaDeliveryAdapter and viewer is not None
            and item.get("mediaType") == "video"):
        return _PlaybackGrantScope(delivery, connection, asset, item, viewer)
    return delivery
