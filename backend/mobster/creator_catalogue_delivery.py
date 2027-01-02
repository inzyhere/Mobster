"""Recheck catalogue eligibility before issuing a short-lived playback grant."""
import re
from urllib.parse import urlsplit

from .creator_cloud_onboarding import _owner
from .creator_multipart_store import load_multipart_target


def version_media_url(transfer,target,version,mime,expires_in):
    transfer._check(target)
    if (not isinstance(version,str) or not 1 <= len(version) <= 1024
            or version == "null" or any(ord(c)<33 or ord(c)>126 for c in version)
            or type(expires_in) is not int or expires_in < 1):
        return None
    from .public_media_policy import MEDIA
    if mime not in MEDIA:
        return None
    params = {"Bucket":target.bucket,"Key":target.key,"VersionId":version}
    head = transfer.client.head_object(**params)
    if head.get("VersionId") != version or head.get("ContentLength") != target.size_bytes:
        return None
    url = transfer.client.generate_presigned_url("get_object",
        Params=dict(params,ResponseContentType=mime,ResponseContentDisposition="inline"),
        ExpiresIn=min(expires_in,300),HttpMethod="GET")
    parsed = urlsplit(url)
    if (len(url)>4096 or parsed.scheme!="https" or parsed.username or parsed.password
            or parsed.fragment or parsed.port not in (None,443)
            or not re.fullmatch(r"s3\.[a-z0-9-]+\.backblazeb2\.com",parsed.hostname or "")):
        return None
    return url


class CreatorCatalogueDelivery:
    def __init__(self, existing, multipart):
        self.existing, self.multipart = existing, multipart

    def resolve_published_asset(self,connection,content_id,*,purpose,expires_in_seconds,
                                feed_item=None,account_id=None, _terabox_upload=None):
        try:
            asset = _owner(content_id)
            viewer = _owner(account_id) if account_id is not None else None
            with connection.cursor() as cur:
                cur.execute("""SELECT 1 FROM mobster_creator_upload_publication WHERE content_id=%s""",(asset,))
                native = cur.fetchone() is not None
            if not native:
                if self.existing is None or _terabox_upload is not None:
                    return None
                return self.existing.resolve_published_asset(connection,content_id,purpose=purpose,
                    expires_in_seconds=expires_in_seconds,feed_item=feed_item,account_id=account_id)
            from .private_media_gateway import protected_asset
            if protected_asset(connection, asset):
                # Creator-provided mutable/TeraBox/B2 origins are not yet
                # supported by the authenticated original byte gateway.
                return None
            if purpose not in {"media","thumbnail"} or not isinstance(feed_item,dict):
                return None
            source = feed_item.get("sourceType")
            if source == "catalogue_asset":
                if feed_item.get("contentId") != asset:
                    return None
            elif source == "social_post":
                post_id = _owner(feed_item.get("contentId"))
                with connection.cursor() as cur:
                    cur.execute("""SELECT 1 FROM social_post sp
                        JOIN content_item p ON p.content_id=sp.post_id
                        JOIN content_item c ON c.content_id=sp.attachment_content_id OR c.content_id=ANY(sp.extra_image_ids)
                        JOIN fluxhub_account a ON a.account_id=p.creator_account_id
                        WHERE sp.post_id=%s AND c.content_id=%s
                          AND mobster_gallery_ready(sp.creator_account_id,sp.extra_image_ids)
                          AND sp.creator_account_id=c.creator_account_id
                          AND p.creator_account_id=sp.creator_account_id
                          AND p.source_type='social_post' AND p.media_type=sp.post_type
                          AND (sp.attachment_content_id<>c.content_id OR sp.post_type=c.media_type)
                          AND p.publication_state='published' AND sp.publication_state='published'
                          AND p.rights_state='cleared' AND p.moderation_state='approved'
                          AND p.safety_state IN ('clean','unscanned')
                          AND p.availability_state='available' AND p.deleted_at IS NULL
                          AND a.account_status='active'
                          AND ((sp.visibility='public' AND p.visibility='public')
                            OR (sp.visibility='followers' AND p.visibility='unlisted'
                                AND %s::uuid IS NOT NULL AND EXISTS
                                (SELECT 1 FROM account_follow f WHERE
                                 f.follower_account_id=%s::uuid
                                 AND f.followed_account_id=p.creator_account_id)))""",
                        (post_id,asset,viewer,viewer))
                    if cur.fetchone() is None:
                        return None
            else:
                return None
            with connection.cursor() as cur:
                cur.execute("""SELECT s.owner_account_id,s.upload_id,p.version_id,c.mime_type,c.media_type
                    FROM mobster_creator_upload_publication p
                    JOIN mobster_creator_multipart_session s ON s.upload_id=p.upload_id
                    JOIN content_item c ON c.content_id=p.content_id AND c.creator_account_id=s.owner_account_id
                    JOIN fluxhub_content_storage_location l ON l.storage_location_id=p.storage_location_id
                       AND l.content_id=c.content_id AND l.content_sha256=p.media_sha256
                       AND l.size_bytes=s.size_bytes AND l.mime_type=c.mime_type
                       AND l.provider_key=s.provider AND l.owner_account_id=s.owner_account_id
                       AND l.provider_object_ref='creator-upload:' || s.upload_id::text
                    JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                    WHERE p.content_id=%s AND p.state='published' AND s.state='completed'
                      AND p.version_id=s.completed_version_id
                      AND c.source_type='catalogue_asset' AND c.visibility='public'
                      AND c.publication_state='published' AND c.rights_state='cleared'
                      AND c.moderation_state='approved' AND c.safety_state IN ('clean','unscanned')
                      AND c.availability_state='available' AND c.deleted_at IS NULL
                      AND a.account_status='active' AND l.state='healthy'
                      AND l.verified_at IS NOT NULL AND l.deletion_status='not_requested'
                      AND (l.retention_until IS NULL OR l.retention_until>now())
                      AND (%s::uuid IS NULL OR NOT EXISTS (SELECT 1 FROM account_block b
                          WHERE (b.blocker_account_id=%s::uuid AND b.blocked_account_id=c.creator_account_id)
                             OR (b.blocked_account_id=%s::uuid AND b.blocker_account_id=c.creator_account_id)))""",
                    (asset,viewer,viewer,viewer))
                row = cur.fetchone()
            if not row or row[4]!=feed_item.get("mediaType"):
                return None
            owner,upload,version,mime,_ = row
            target,subject,state,_,bucket_id = load_multipart_target(connection,owner,upload)
            if state!="completed":
                return None
            if purpose == "thumbnail":
                if row[4] not in {"video", "audio"}:
                    return None
                # Issue a custom poster only after the same public catalogue and viewer checks.
                from .custom_video_thumbnail import url
                return url(connection, asset)
            if target.provider == "terabox":
                from .terabox_delivery import grant
                cloud = self.multipart.terabox
                if not cloud.approved(subject) or bucket_id != cloud.namespace:
                    return None
                if _terabox_upload is not None:
                    if target.upload_id != _terabox_upload:
                        return None
                    return target, subject, bucket_id, version, mime
                return grant(cloud, asset, viewer, feed_item, target, expires_in_seconds)
            if _terabox_upload is not None:
                return None
            self.multipart._verified(target.owner,target.connection_id,target.provider,subject)
            transfer = self.multipart._transfer(target.owner,target.connection_id,target.provider,
                                                 subject,target.bucket,bucket_id)
            return version_media_url(transfer,target,version,mime,expires_in_seconds)
        except Exception:
            # Never fall back to mutable latest or another origin for a creator asset.
            return None

    def music_download_eligible_ids(self,connection,content_ids,account_id):
        return self.existing.music_download_eligible_ids(connection,content_ids,account_id) if self.existing else set()

    def resolve_music_download(self,connection,content_id,account_id):
        return self.existing.resolve_music_download(connection,content_id,account_id) if self.existing else None
