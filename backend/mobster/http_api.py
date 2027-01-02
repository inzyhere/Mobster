"""Small WSGI boundary for Mobster discovery and identity/session endpoints.

Bearer verification remains injected by the host. Password and passkey handlers
are available only when their trusted backend services are configured.
"""
import json
import hashlib
import hmac
import logging
import os
import re
import uuid
from typing import Protocol
from urllib.parse import parse_qs

from .factor_login import FactorRequired, FactorUnavailable
from .factor_management import EnrollmentUnavailable
from .auth_service import (
    InvalidAuthInput, InvalidCredentials, RefreshReplayDetected, UsernameUnavailable,
)
from .passkey_service import InvalidPasskey, PasskeyConflict
from .phone_signup import (
    SignupProofRequired, SignupRateLimited, SmsUnavailable, PhoneSignupConflict,
)
from .email_signup import EmailUnavailable, EmailSignupConflict
from .recovery_service import RecoveryDeliveryUnavailable
from .provider_gateway import PROVIDER_PATHS, discover_provider, UnsupportedProviderSurface, ProviderUnavailable
from .native_live_control import LiveRoomControl, LiveConflict, LiveNotFound, enabled as live_control_enabled, authorized_ingest
from .native_live_grants import LiveGrantService, enabled as live_grants_enabled, authorized_edge
from .native_live_chat import LiveChat, enabled as live_chat_enabled
from .native_live_chat_reports import LiveChatReports
from .feed_repository import (
    IdempotencyConflict,
    InvalidFeedCursor,
    InvalidFeedSession,
    ModeratorAccessDenied,
    PostgresFeedRepository,
)
from .upload_policy import MAX_UPLOAD_FILE_BYTES
from .upload_service import (
    PostgresUploadCoordinator,
    UploadIdempotencyConflict,
    UploadNotFound,
    UploadStorageUnavailable,
    UploadTooLarge,
)

_MAX_BODY_BYTES = 64 * 1024
_ALLOWED_SURFACES = {"home", "shorts", "topic", "creator", "music", "live"}



def native_media_options(query, adaptive_secret=None):
    if query=="adaptive=1":
        return {"include_caption":True,"adaptive_secret":adaptive_secret}
    # Only the existing exact opt-in queries and known quality tiers are accepted.
    if query=="thumbnail=1":
        return {"include_thumbnail":True}
    if query=="caption=1":
        return {"include_caption":True}
    if query=="qualities=1":
        result={"include_qualities":True}
        if adaptive_secret is not None:
            result["adaptive_secret"]=adaptive_secret
        return result
    if query=="quality=0":
        return {"include_caption":True}
    if query in {"quality="+str(tier) for tier in (144,240,360,480,720,1080)}:
        return {"include_caption":True,"quality":int(query.split("=")[1])}
    if query.startswith(("quality=","qualities=")):
        raise ValueError("invalid native video quality")
    return {}


class MediaDeliveryAdapter(Protocol):
    """Trusted signer for published catalogue objects whose stored object-version snapshot still matches storage."""

    def resolve_published_asset(
        self, connection, content_id, *, purpose: str, expires_in_seconds: int,
        feed_item=None, account_id=None,
    ) -> str | None:
        """Return a short-lived HTTPS URL for purpose='media' or 'thumbnail'.

        Implementations must re-check publication, rights, moderation, safety,
        availability and the stored object-version snapshot before signing.
        """
        ...


class FeedHttpApi:
    def __init__(self, connection_factory, cursor_secret, authenticate_bearer,
                 repository_factory=PostgresFeedRepository, upload_storage=None,
                 upload_max_size_bytes=MAX_UPLOAD_FILE_BYTES, media_delivery=None,
                 auth_service=None, passkey_service=None, recovery_service=None, verify_migration=None,
                 creator_multipart_service=None, creator_publication_service=None,
                 phone_signup_required=False, phone_signup_service=None,
                 email_signup_required=False, email_signup_service=None, factor_login=None, factor_management=None,
                 public_topic_cache=None):
        if not callable(connection_factory):
            raise ValueError("connection_factory is required")
        if not isinstance(cursor_secret, (bytes, bytearray)) or len(cursor_secret) < 32:
            raise ValueError("cursor_secret must contain at least 32 random bytes")
        if not callable(authenticate_bearer):
            raise ValueError("authenticate_bearer callback is required")
        from .ephemeral_api import connection
        self.connection_factory = lambda: connection(connection_factory)
        self.cursor_secret = bytes(cursor_secret)
        self.authenticate_bearer = authenticate_bearer
        self.repository_factory = repository_factory
        self.upload_storage = upload_storage
        self.upload_max_size_bytes = min(int(upload_max_size_bytes), MAX_UPLOAD_FILE_BYTES)
        self.media_delivery = media_delivery
        self.verify_migration = verify_migration
        self.auth_service = auth_service
        self.factor_login = factor_login
        self.factor_management = factor_management
        self.passkey_service = passkey_service
        self.recovery_service = recovery_service
        self.creator_multipart_service = creator_multipart_service
        self.creator_publication_service = creator_publication_service
        self.phone_signup_required = bool(phone_signup_required)
        self.phone_signup_service = phone_signup_service
        self.email_signup_required = bool(email_signup_required)
        self.email_signup_service = email_signup_service
        self.public_topic_cache = public_topic_cache

    def _annotate_music_downloads(self, connection, result, account_id):
        rows = result.get("items", [])
        ids = [row["contentId"] for row in rows if row.get("contentId")
               and row.get("mediaType") == "audio" and row.get("sourceType") == "catalogue_asset"]
        eligible = set()
        lookup = getattr(self.media_delivery, "music_download_eligible_ids", None)
        if account_id and ids and callable(lookup):
            # Keep feed transactions intact if optional eligibility metadata fails.
            # psycopg nested transactions are savepoints.
            try:
                with connection.transaction():
                    eligible = lookup(connection, ids, account_id)
            except Exception:
                eligible = set()
        for row in rows:
            row["downloadAllowed"] = row.get("contentId") in eligible

    def _annotate_music_artwork(self, connection, result, account_id):
        from urllib.parse import urlsplit
        from .video_thumbnail import optional_thumbnail_url
        rows = result.get("items", [])
        requests = []
        for index, item in enumerate(rows):
            item["mediaUrl"] = None
            item["thumbnailUrl"] = None
            if (item.get("mediaType") == "audio" and item.get("sourceType") == "catalogue_asset"
                    and item.get("hasThumbnail") and item.get("contentId")):
                requests.append((index, item["contentId"], item, ("thumbnail",)))
        if not requests or self.media_delivery is None:
            return
        batch = getattr(self.media_delivery, "resolve_feed_page_urls", None)
        if callable(batch):
            try:
                with connection.transaction():
                    found = batch(connection, requests, expires_in_seconds=300, account_id=account_id)
                if not isinstance(found, dict):
                    return
                for index, _, item, _ in requests:
                    entry = found.get(index, {})
                    url = entry.get("thumbnail") if isinstance(entry, dict) else None
                    if not isinstance(url, str) or len(url) > 4096:
                        continue
                    parsed = urlsplit(url)
                    if (parsed.scheme == "https" and parsed.hostname and parsed.username is None
                            and parsed.password is None and not parsed.fragment and parsed.port in (None, 443)):
                        item["thumbnailUrl"] = url
            except Exception:
                pass  # No fallback after failed bulk authorization.
        else:
            for _, asset, item, _ in requests:
                item["thumbnailUrl"] = optional_thumbnail_url(connection, self.media_delivery, asset, item, account_id)

    @staticmethod
    def _rollback(connection):
        if connection is not None:
            try:
                connection.rollback()
            except Exception:
                pass

    @staticmethod
    def _response(start_response, status, payload):
        body = json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")
        headers = [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        if isinstance(payload, dict) and payload.get("requestId"):
            headers.append(("X-Request-ID", payload["requestId"]))
        start_response(status, headers)
        return [body]

    @staticmethod
    def _conditional_metadata_response(start_response, environ, account_id, route, payload):
        """Only complete, already-authorized metadata projections may use validators.
        No grants or credentials; the validator is bound to account and representation."""
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
        tag = '"' + hashlib.sha256(str(account_id).encode() + b"\0" + route.encode() + b"\0" + canonical).hexdigest() + '"'
        headers = [("Cache-Control", "private, no-store"), ("ETag", tag),
                   ("Vary", "Authorization"), ("X-Content-Type-Options", "nosniff")]
        candidate = FeedHttpApi._header(environ, "If-None-Match")
        if re.fullmatch(r'"[0-9a-f]{64}"', candidate) and hmac.compare_digest(candidate, tag):
            start_response("304 Not Modified", headers)
            return []
        headers.extend([("Content-Type", "application/json; charset=utf-8"),
                        ("Content-Length", str(len(canonical)))])
        start_response("200 OK", headers)
        return [canonical]

    def _social_write_response(self, start_response, environ, connection, account_id, route, payload, handler, request_id):
        from .social_mutation_receipts import enabled, change_once
        from .library_service import LibraryMutationConflict, LibraryMutationReceiptLimit
        key = self._header(environ, "Idempotency-Key")
        if key and not enabled():
            self._rollback(connection)
            return self._response(start_response, "503 Service Unavailable",
                                  self._problem(request_id,503,"social_outbox_disabled","Durable social sync unavailable"))
        try:
            if key:
                result, _ = change_once(connection, account_id, route, payload, key, handler)
            else:
                result = handler(connection, account_id, payload)
        except LibraryMutationConflict:
            self._rollback(connection)
            return self._response(start_response, "409 Conflict",
                                  self._problem(request_id,409,"idempotency_conflict","Mutation ID already used"))
        except LibraryMutationReceiptLimit:
            self._rollback(connection)
            return self._response(start_response, "429 Too Many Requests",
                                  self._problem(request_id,429,"social_mutation_capacity","Try again later"))
        connection.commit()
        return self._response(start_response,"200 OK",result)

    @staticmethod
    def _problem(request_id, status, code, title, detail=None, retryable=False):
        problem = {
            "type": "about:blank",
            "code": code,
            "title": title,
            "status": status,
            "retryable": retryable,
            "requestId": request_id,
        }
        if detail:
            problem["detail"] = detail
        return problem

    @staticmethod
    def _header(environ, name):
        return environ.get("HTTP_" + name.upper().replace("-", "_"), "").strip()

    def _account_id(self, environ):
        authorization = self._header(environ, "Authorization")
        if not authorization:
            return None
        match = re.fullmatch(r"Bearer\s+([^\s]+)", authorization, flags=re.IGNORECASE)
        if not match:
            raise PermissionError("invalid authorization header")
        try:
            account_id = self.authenticate_bearer(match.group(1))
        except Exception:
            raise PermissionError("invalid or expired bearer token")
        if not account_id:
            raise PermissionError("invalid or expired bearer token")
        try:
            from .ephemeral_api import viewer
            identity = str(uuid.UUID(str(account_id)))
            viewer.set(identity)
            return identity
        except (ValueError, TypeError, AttributeError):
            raise PermissionError("invalid authenticated account")

    @staticmethod
    def _read_json(environ, max_body_bytes=_MAX_BODY_BYTES):
        content_type = environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise ValueError("Content-Type must be application/json")
        try:
            length = int(environ.get("CONTENT_LENGTH") or "0")
        except ValueError:
            raise ValueError("invalid content length")
        if length < 1:
            raise ValueError("request body must not be empty")
        if length > max_body_bytes:
            raise OverflowError("request body exceeds configured limit")
        raw = environ["wsgi.input"].read(length)
        if len(raw) != length:
            raise ValueError("incomplete request body")
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("request body must be valid UTF-8 JSON")
        if not isinstance(value, dict):
            raise ValueError("request body must be a JSON object")
        return value

    def __call__(self, environ, start_response):
        from .ephemeral_api import viewer
        marker = viewer.set("")
        try:
            return self._route(environ, start_response)
        finally:
            viewer.reset(marker)

    def _route(self, environ, start_response):
        request_id = str(uuid.uuid4())
        method = environ.get("REQUEST_METHOD", "GET").upper()
        path = environ.get("PATH_INFO", "")
        if path in ("/me/privacy","/me/follow-requests","/me/social-capabilities") or path.startswith(
                ("/stories/","/dm/","/me/follow-requests/","/me/followers/")):
            from .ephemeral_api import dispatch
            return dispatch(self,environ,start_response,request_id)
        from .private_media_gateway import PREFIX as private_original_prefix, serve as serve_private_original
        if path.startswith(private_original_prefix):
            return serve_private_original(self,environ,start_response)
        from .custom_video_thumbnail import PREFIX as custom_thumbnail_prefix, serve as serve_custom_thumbnail
        if path.startswith(custom_thumbnail_prefix):
            return serve_custom_thumbnail(self, environ, start_response)
        from .hls_delivery import PREFIX as hls_prefix, serve as serve_hls
        if path.startswith(hls_prefix):
            return serve_hls(self, environ, start_response)
        from .terabox_delivery import PREFIX, serve
        if path.startswith(PREFIX):
            return serve(self, environ, start_response)
        from .creator_multipart_api import matches as multipart_matches, dispatch as multipart_dispatch
        if multipart_matches(path):
            return multipart_dispatch(self, environ, start_response, request_id)
        from .creator_cloud_api import ROUTES as creator_cloud_routes, dispatch as creator_cloud_dispatch
        if path in creator_cloud_routes:
            return creator_cloud_dispatch(self, environ, start_response, request_id)
        live_schedule_route = path == "/live/rooms"
        live_owner_match = re.fullmatch(r"/live/rooms/([0-9a-f-]{36})/(cancel|end|finish)", path)
        live_ingest_match = re.fullmatch(r"/live/control/rooms/([0-9a-f-]{36})/events", path)
        live_slot_route = path == "/live/control/slot"
        live_cleanup_match = re.fullmatch(r"/live/control/rooms/([0-9a-f-]{36})/cleanup", path)
        live_grant_match = re.fullmatch(r"/live/rooms/([0-9a-f-]{36})/grants/(publish|view)/(issue|revoke|renew)", path)
        live_edge_match = re.fullmatch(r"/live/control/rooms/([0-9a-f-]{36})/authorize(?:/(publish|view))?", path)
        live_grant_route = bool(live_grant_match or live_edge_match)
        live_chat_match = re.fullmatch(r"/live/rooms/([0-9a-f-]{36})/chat(?:/(remove|moderation|report))?", path)
        pulse_match = re.fullmatch(r"/live/rooms/([0-9a-f-]{36})/pulse(?:/(pause|[0-9a-f-]{36}/(?:join|leave)))?", path)
        external_pulse_match = re.fullmatch(r"/live/external/(live_[0-9a-f]{64})/pulse/(snapshot|create|[0-9a-f-]{36}/(?:join|leave))",path)
        if external_pulse_match and method!="POST":
            return self._response(start_response,"405 Method Not Allowed",
                self._problem(request_id,405,"method_not_allowed","Method Not Allowed"))
        if pulse_match and method not in ({"GET","POST"} if pulse_match.group(2) is None else {"POST"}):
            return self._response(start_response,"405 Method Not Allowed",
                self._problem(request_id,405,"method_not_allowed","Method Not Allowed"))
        live_chat_dashboard = path in {"/moderation/live-chat", "/moderation/live-chat-reports"}
        live_control_route = bool(live_schedule_route or live_owner_match or live_ingest_match or live_cleanup_match or live_slot_route or live_grant_route or live_chat_match or live_chat_dashboard)
        live_dashboard_route = live_schedule_route and method == "GET"
        live_chat_read = live_chat_match and method == "GET" and live_chat_match.group(2) not in {"remove","report"}
        if live_control_route and method != "POST" and not live_dashboard_route and not live_chat_read and not (live_chat_dashboard and method == "GET"):
            return self._response(start_response, "405 Method Not Allowed",
                self._problem(request_id, 405, "method_not_allowed", "Method Not Allowed"))
        rights_match = re.fullmatch(r"/social/posts/([0-9a-fA-F-]{36})/rights-declarations", path)
        is_rights_route = rights_match is not None
        review_match = re.fullmatch(
            r"/moderation/rights-declarations/([0-9a-fA-F-]{36})", path
        )
        is_review_route = review_match is not None
        is_review_queue_route = path == "/moderation/rights-declarations"
        content_review_match = re.fullmatch(
            r"/moderation/social-posts/([0-9a-fA-F-]{36})", path
        )
        is_content_review_route = content_review_match is not None
        is_content_review_queue_route = path == "/moderation/social-posts"
        asset_rights_match = re.fullmatch(r"/catalogue/assets/([0-9a-fA-F-]{36})/rights-declarations", path)
        asset_rights_submit_route = asset_rights_match is not None
        asset_rights_review_match = re.fullmatch(r"/moderation/asset-rights-declarations/([0-9a-fA-F-]{36})", path)
        asset_rights_review_route = asset_rights_review_match is not None
        asset_rights_queue_route = path == "/moderation/asset-rights-declarations"
        asset_moderation_match = re.fullmatch(r"/moderation/catalogue-assets/([0-9a-fA-F-]{36})", path)
        asset_moderation_route = asset_moderation_match is not None
        asset_moderation_queue_route = path == "/moderation/catalogue-assets"
        asset_status_match = re.fullmatch(r"/catalogue/assets/([0-9a-fA-F-]{36})", path)
        asset_status_route = asset_status_match is not None
        asset_download_match = re.fullmatch(r"/catalogue/assets/([0-9a-fA-F-]{36})/download-url", path)
        asset_download_route = asset_download_match is not None
        asset_download_policy_match = re.fullmatch(r"/catalogue/assets/([0-9a-fA-F-]{36})/download-policy", path)
        asset_download_policy_route = asset_download_policy_match is not None
        asset_publish_match = re.fullmatch(r"/catalogue/assets/([0-9a-fA-F-]{36})/publish", path)
        asset_publish_route = asset_publish_match is not None
        upload_finalize_match = re.fullmatch(
            r"/uploads/([0-9a-fA-F-]{36})/finalize", path
        )
        is_upload_finalize_route = upload_finalize_match is not None
        is_upload_create_route = path == "/uploads"
        is_auth_account_route = path == "/auth/accounts"
        is_phone_signup_route = path in {"/auth/signup/phone/send", "/auth/signup/phone/verify"}
        is_email_signup_route = path in {"/auth/signup/email/send", "/auth/signup/email/verify"}
        is_auth_username_session_route = path == "/auth/username-sessions"
        is_auth_refresh_route = path == "/auth/refresh"
        is_auth_logout_route = path == "/auth/logout"
        is_recovery_contacts_route = path == "/auth/recovery-contacts"
        is_recovery_consume_route = path == "/auth/recovery-links/consume"
        is_owner_uploads_route = path == "/me/uploads"
        is_account_profile_route = path == "/me/account-profile"
        library_match = re.fullmatch(r"/me/library/(saved|liked|disliked|history)", path)
        community_media_match = re.fullmatch(r"/community/media/([0-9a-fA-F-]{36})(?:/([1-9]))?", path)
        is_community_media_route = community_media_match is not None
        is_comment_route = path == "/community/comments"
        discussion_resolve = path in {"/community/discussions/resolve", "/community/discussions/count"}
        if discussion_resolve and method != "POST":
            return self._response(start_response, "405 Method Not Allowed",
                self._problem(request_id, 405, "method_not_allowed", "Method Not Allowed"))
        comment_gif_route = path in {"/community/comment-gifs/recent", "/community/comment-gifs/search",
                                    "/community/comment-gifs/item", "/community/comment-gifs/client-config"}
        if comment_gif_route and method != "GET":
            return self._response(start_response, "405 Method Not Allowed",
                self._problem(request_id, 405, "method_not_allowed", "Method Not Allowed"))
        gallery_submit = path == "/community/comment-media"
        gallery_match = re.fullmatch(r"/(community|moderation)/comment-media/([0-9a-fA-F-]{36})", path)
        if (gallery_submit or gallery_match) and method != "POST":
            return self._response(start_response, "405 Method Not Allowed",
                self._problem(request_id, 405, "method_not_allowed", "Method Not Allowed"))
        is_comment_review_route = path == "/moderation/comments"
        is_report_route = path == "/community/reports"
        is_report_review_route = path == "/moderation/reports"
        is_review_access_route = path == "/moderation/access"
        is_safety_queue_route = path == "/moderation/safety"
        preview_match = re.fullmatch(r"/moderation/preview/([0-9a-fA-F-]{36})",path)
        is_preview_route = preview_match is not None
        is_withdraw_route = path in {"/me/posts/withdraw", "/me/posts/edit", "/me/content/delete"}
        is_post_like_route = path == "/community/likes"
        is_post_share_route = path == "/community/shares"
        asset_grant_match = re.fullmatch(r"/community/assets/([0-9a-fA-F-]{36})", path)
        is_asset_grant = asset_grant_match is not None
        is_avatar_route = path in {"/me/avatar", "/me/avatar/draft"}
        profile_match = re.fullmatch(r"/community/profiles/([0-9a-fA-F-]{36})(?:/(followers|following|posts|assets|media))?", path)
        is_relationship_read = profile_match is not None or path == "/me/blocked"
        is_account_search = path == "/community/accounts/search"
        is_social_text_policy = path == "/me/mention-policy"
        is_block_route = path == "/me/block"
        is_follow_route = path == "/me/follow"
        is_notification_route = path in {"/me/notifications", "/me/notifications/preferences", "/me/notifications/devices"}
        share_match = re.fullmatch(r"/community/posts/([0-9a-fA-F-]{36})", path)
        is_community_route = path in {"/community/posts", "/me/posts"} or share_match is not None
        is_engagement_sync_route = path == "/me/engagement"
        is_creator_suppression_route = path == "/me/recommendations/hidden-creators"
        is_external_subscription_route = path == "/me/subscriptions/external"
        is_library_state_route = path == "/me/library/state"
        is_library_route = library_match is not None or is_library_state_route
        is_username_claim_route = path == "/me/username"
        is_my_profile_route = path == "/me/profile"
        is_credentials_route = path == "/me/credentials"
        passkey_revoke_match = re.fullmatch(r"/me/passkeys/([A-Za-z0-9_-]{1,1400})", path)
        is_passkey_revoke_route = passkey_revoke_match is not None
        passkey_routes = {
            "/auth/passkeys/registration/options",
            "/auth/passkeys/registration/verify",
            "/auth/passkeys/authentication/options",
            "/auth/passkeys/authentication/verify",
        }
        is_passkey_route = path in passkey_routes
        factor_recovery_route = path in {"/auth/totp/recovery/options", "/auth/totp/recovery/verify",
                                         "/auth/totp/reset/options", "/auth/totp/reset/confirm"}
        factor_management_route = path in {"/me/security/totp", "/me/security/totp/enroll",
                                           "/me/security/totp/confirm", "/me/security/totp/disable",
                                           "/me/security/totp/backup-codes"}
        is_auth_route = (
            factor_recovery_route or is_auth_account_route or is_phone_signup_route or is_email_signup_route or is_auth_username_session_route or is_auth_refresh_route
            or is_auth_logout_route or is_recovery_contacts_route or is_recovery_consume_route
            or is_passkey_route or path in {"/auth/totp/verify", "/auth/confirm", "/auth/password", "/auth/usernames/availability",
                                            "/auth/passkeys/signup/verify", "/auth/passkeys/migration/options",
                                            "/auth/passkeys/migration/verify"}
        )
        is_account_security_route = is_credentials_route or is_passkey_revoke_route or factor_management_route
        if factor_management_route and method != ("GET" if path == "/me/security/totp" else "POST"):
            return self._response(start_response,"405 Method Not Allowed",
                                  self._problem(request_id,405,"method_not_allowed","Method Not Allowed"))
        music_playback_match = re.fullmatch(r"/feed/music/([0-9a-fA-F-]{36})/playback", path)
        music_download_match = re.fullmatch(r"/music/tracks/([0-9a-fA-F-]{36})/download", path)
        music_eligibility_match = re.fullmatch(r"/music/tracks/([0-9a-fA-F-]{36})/download-eligibility", path)
        music_policy_match = re.fullmatch(r"/music/tracks/([0-9a-fA-F-]{36})/download-policy", path)
        music_policy_queue = path == "/music/download-policies/pending"
        if (music_policy_match and method not in {"GET","POST"}) or (music_policy_queue and method != "GET"):
            return self._response(start_response, "405 Method Not Allowed",
                self._problem(request_id, 405, "method_not_allowed", "Method Not Allowed"))
        music_library_match = re.fullmatch(r"/music/library/(recent|saved|liked)", path)
        music_open_route = path == "/music/discover/openverse"
        from .provider_batch import BATCH_PATH
        provider_batch_route = path == BATCH_PATH
        if provider_batch_route and method != "POST":
            return self._response(start_response, "405 Method Not Allowed",
                self._problem(request_id, 405, "method_not_allowed", "Method Not Allowed"))
        provider_name = PROVIDER_PATHS.get(path)
        video_provider_route = provider_name is not None
        music_creator_route = path == "/music/creators"
        music_playlist_route = path == "/music/playlists"
        music_playlist_tracks_match = re.fullmatch(r"/music/playlists/([0-9a-fA-F-]{36})/tracks", path)
        if music_playlist_route and method not in {"GET", "POST"}:
            return self._response(start_response, "405 Method Not Allowed", self._problem(request_id, 405, "method_not_allowed", "Method Not Allowed"))
        if (music_playback_match or music_download_match or music_eligibility_match or music_library_match or music_playlist_tracks_match or music_creator_route or music_open_route or video_provider_route) and method != "GET":
            return self._response(start_response, "405 Method Not Allowed", self._problem(request_id, 405, "method_not_allowed", "Method Not Allowed"))
        if path not in {"/feed", "/feed/events", "/feed/feedback", "/social/posts", "/topics", "/me/events"} and not is_rights_route and not is_review_route and not is_review_queue_route and not is_content_review_route and not is_content_review_queue_route and not asset_rights_submit_route and not asset_rights_review_route and not asset_rights_queue_route and not asset_moderation_route and not asset_moderation_queue_route and not asset_status_route and not asset_download_route and not asset_download_policy_route and not asset_publish_route and not is_upload_create_route and not is_upload_finalize_route and not is_auth_route and not is_account_security_route and not is_owner_uploads_route and not is_my_profile_route and not is_account_profile_route and not is_username_claim_route and not is_library_route and not is_engagement_sync_route and not is_creator_suppression_route and not is_external_subscription_route and not is_community_route and not is_notification_route and not is_follow_route and not is_post_like_route and not is_post_share_route and not is_comment_route and not discussion_resolve and not gallery_submit and not gallery_match and not comment_gif_route and not is_comment_review_route and not is_community_media_route and not is_relationship_read and not is_block_route and not is_account_search and not is_social_text_policy and not is_asset_grant and not is_avatar_route and not is_report_route and not is_report_review_route and not is_withdraw_route and not is_review_access_route and not is_safety_queue_route and not is_preview_route and not music_playback_match and not music_download_match and not music_eligibility_match and not music_policy_match and not music_policy_queue and not music_library_match and not music_playlist_route and not music_playlist_tracks_match and not music_creator_route and not music_open_route and not video_provider_route and not provider_batch_route and not live_control_route and not pulse_match and not external_pulse_match:
            return self._response(start_response, "404 Not Found",
                                  self._problem(request_id, 404, "not_found", "Not Found"))
        if (path in {"/feed", "/feed/feedback", "/topics", "/moderation/rights-declarations", "/moderation/social-posts", "/moderation/asset-rights-declarations", "/moderation/catalogue-assets"} and method != "GET") or ((asset_status_route or asset_download_route) and method != "GET") or (asset_download_policy_route and method not in {"GET", "PATCH"}) or (
            (path in {"/feed/events", "/social/posts", "/uploads"} or is_rights_route or is_upload_finalize_route or asset_rights_submit_route or asset_publish_route) and method != "POST"
        ) or ((is_review_route or is_content_review_route or asset_rights_review_route or asset_moderation_route) and method != "PATCH") or (is_auth_route and method != "POST") or (is_credentials_route or is_owner_uploads_route or (is_my_profile_route and method == "GET")) and method != "GET" or (is_my_profile_route and method not in {"GET", "PATCH"}) or (is_account_profile_route and method != "POST") or (is_username_claim_route and method != "POST") or (is_passkey_revoke_route and method != "DELETE") or ((is_library_route or is_engagement_sync_route or is_creator_suppression_route or is_external_subscription_route) and method not in {"GET", "POST"}) or (is_community_route and method != "GET") or (is_notification_route and method not in {"GET", "POST"}) or ((is_follow_route or is_post_like_route or is_post_share_route) and method != "POST") or ((is_comment_route or is_comment_review_route) and method not in {"GET", "POST"}) or (is_community_media_route and method != "POST") or (is_block_route and method != "POST") or (is_relationship_read and method != "GET") or (is_social_text_policy and method not in {"GET","POST"}) or ((is_account_search or is_asset_grant or is_avatar_route or is_report_route or is_withdraw_route) and method != "POST") or (is_report_review_route and method not in {"GET","POST"}) or ((is_review_access_route or is_safety_queue_route) and method != "GET") or (is_preview_route and method != "POST"):
            return self._response(start_response, "405 Method Not Allowed",
                                  self._problem(request_id, 405, "method_not_allowed", "Method Not Allowed"))

        connection = None
        try:
            migration = path in {"/auth/passkeys/migration/options", "/auth/passkeys/migration/verify"}
            account_id = None if migration or live_ingest_match or live_edge_match or live_cleanup_match or live_slot_route else self._account_id(environ)
            if comment_gif_route:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .comment_gifs import GifProviderUnavailable, active_provider, klipy_client_config, lookup, search_active
                raw = environ.get("QUERY_STRING", "")
                if len(raw) > 1200:
                    raise ValueError("invalid GIF query")
                query = parse_qs(raw, keep_blank_values=True, max_num_fields=3)
                if any(len(v) != 1 for v in query.values()):
                    raise ValueError("invalid GIF query")
                try:
                    if path.endswith("/client-config") and not query:
                        result = klipy_client_config(account_id)
                    elif path.endswith("/recent") and not query:
                        provider = active_provider(account_id)
                        if provider is None:
                            result = {"items": [], "enabled": False}
                        else:
                            from .comment_service import recent_comment_gifs
                            connection = self.connection_factory()
                            result = {**recent_comment_gifs(connection, account_id, provider),
                                       "enabled": True, "source": provider, "directClient": provider == "klipy"}
                            connection.commit()
                    elif path.endswith("/search") and not set(query) - {"q", "page"}:
                        result = search_active(query.get("q", [""])[0], int(query.get("page", ["0"])[0]), account_id=account_id)
                    elif path.endswith("/item") and set(query) == {"provider", "id"}:
                        result = {"item": lookup(query["provider"][0], query["id"][0])}
                    else:
                        raise ValueError("invalid GIF query")
                except GifProviderUnavailable:
                    return self._response(start_response, "503 Service Unavailable",
                        self._problem(request_id, 503, "comment_gif_unavailable", "GIFs temporarily unavailable"))
                return self._response(start_response, "200 OK", result)
            if path == "/me/events":
                from .realtime_events import enabled, replay
                if method != "GET":
                    return self._response(start_response,"405 Method Not Allowed",
                        self._problem(request_id,405,"method_not_allowed","Method Not Allowed"))
                if not account_id:
                    raise PermissionError("sign-in is required")
                if not enabled():
                    return self._response(start_response,"503 Service Unavailable",
                        self._problem(request_id,503,"realtime_unavailable","Realtime unavailable"))
                raw=environ.get("QUERY_STRING","")
                if len(raw)>128:
                    raise ValueError("invalid event query")
                query=parse_qs(raw,keep_blank_values=True)
                if set(query)-{"after","limit"} or any(len(v)!=1 for v in query.values()):
                    raise ValueError("invalid event query")
                connection=self.connection_factory()
                result=replay(connection,account_id,query.get("after",[None])[0],int(query.get("limit",["64"])[0]))
                connection.commit()
                return self._response(start_response,"200 OK",result)
            if live_chat_dashboard:
                if not live_control_enabled() or not live_chat_enabled():
                    return self._response(start_response, "503 Service Unavailable",
                        self._problem(request_id, 503, "native_live_unavailable", "Native Live chat unavailable"))
                if not account_id:
                    raise PermissionError("sign-in required")
                raw = environ.get("QUERY_STRING", "")
                if len(raw) > 128:
                    raise ValueError("invalid moderation query")
                connection = self.connection_factory()
                reports = path == "/moderation/live-chat-reports"
                chat = LiveChatReports(connection) if reports else LiveChat(connection)
                if method == "GET":
                    query = parse_qs(raw, keep_blank_values=True)
                    if set(query) - {"limit"} or any(len(v) != 1 for v in query.values()):
                        raise ValueError("invalid moderation query")
                    limit = int(query.get("limit", ["25"])[0])
                    result = chat.queue(account_id, limit=limit) if reports else chat.global_queue(account_id, limit=limit)
                else:
                    if raw:
                        raise ValueError("review does not accept query parameters")
                    payload = self._read_json(environ)
                    result = chat.review(account_id, payload) if reports else chat.review_global(account_id, payload)
                connection.commit()
                return self._response(start_response, "200 OK", result)
            if external_pulse_match:
                from .native_pulse import ExternalPulse, enabled as pulse_enabled
                from .external_pulse_status import identity, verified_status
                if not pulse_enabled() or os.getenv("MOBSTER_EXTERNAL_PULSE_ENABLED","false").lower()!="true":
                    return self._response(start_response,"503 Service Unavailable",
                        self._problem(request_id,503,"pulse_unavailable","Pulse unavailable"))
                if not account_id:
                    raise PermissionError("sign-in required")
                if environ.get("QUERY_STRING",""):
                    raise ValueError("invalid Pulse query")
                key,operation=external_pulse_match.groups()
                payload=self._read_json(environ)
                if not isinstance(payload,dict) or not {"provider","providerStreamId"}<=set(payload):
                    raise ValueError("missing external stream identity")
                provider,native_id=identity(key,payload["provider"],payload["providerStreamId"])
                fields={k:v for k,v in payload.items() if k not in {"provider","providerStreamId"}}
                if operation in {"snapshot"} or operation.endswith("/leave"):
                    if fields:
                        raise ValueError("invalid Pulse fields")
                elif operation=="create":
                    if set(fields)!={"momentId","expression"}:
                        raise ValueError("invalid Pulse fields")
                elif set(fields)!={"expression"}:
                    raise ValueError("invalid Pulse fields")
                status="unverifiable" if operation.endswith("/leave") else verified_status(
                    self.connection_factory,key,provider,native_id)
                if not operation.endswith("/leave") and status!="live":
                    code={"ended":"stream_not_live","upcoming":"stream_not_live",
                          "unavailable":"stream_unavailable"}.get(status,"stream_unverifiable")
                    return self._response(start_response,"409 Conflict",
                        self._problem(request_id,409,code,"External live stream unavailable"))
                connection=self.connection_factory()
                pulse=ExternalPulse(connection,key,status)
                if operation=="snapshot":
                    result=pulse.snapshot(account_id,pulse.scope)
                elif operation=="create":
                    result=pulse.create(account_id,pulse.scope,fields)
                else:
                    moment,action=operation.split("/")
                    result=pulse.join(account_id,pulse.scope,moment,fields) if action=="join" else pulse.leave(account_id,pulse.scope,moment)
                connection.commit()
                return self._response(start_response,"200 OK",result)
            if pulse_match:
                from .native_pulse import NativePulse, enabled as pulse_enabled
                if not live_control_enabled() or not pulse_enabled():
                    return self._response(start_response,"503 Service Unavailable",
                        self._problem(request_id,503,"pulse_unavailable","Pulse unavailable"))
                if not account_id:
                    raise PermissionError("sign-in required")
                if environ.get("QUERY_STRING",""):
                    raise ValueError("invalid Pulse query")
                room,operation=pulse_match.groups()
                connection=self.connection_factory()
                pulse=NativePulse(connection)
                if method=="GET":
                    result=pulse.snapshot(account_id,room)
                else:
                    payload=self._read_json(environ)
                    if operation is None:
                        result=pulse.create(account_id,room,payload)
                    elif operation=="pause":
                        result=pulse.pause(account_id,room,payload)
                    else:
                        moment,action=operation.split("/")
                        if action=="join":
                            result=pulse.join(account_id,room,moment,payload)
                        else:
                            if payload!={}:
                                raise ValueError("invalid Pulse withdrawal")
                            result=pulse.leave(account_id,room,moment)
                connection.commit()
                return self._response(start_response,"200 OK",result)
            if live_chat_match:
                if not live_control_enabled() or not live_chat_enabled():
                    return self._response(start_response, "503 Service Unavailable",
                        self._problem(request_id, 503, "native_live_unavailable", "Native Live chat unavailable"))
                if not account_id:
                    raise PermissionError("sign-in required")
                if environ.get("QUERY_STRING", ""):
                    raise ValueError("chat does not accept query parameters")
                room, operation = live_chat_match.groups()
                connection = self.connection_factory()
                chat = LiveChat(connection)
                if method == "GET":
                    result = chat.queue(account_id, room) if operation == "moderation" else chat.snapshot(account_id, room)
                else:
                    payload = self._read_json(environ)
                    if operation == "moderation":
                        result = chat.review(account_id, room, payload)
                    elif operation == "remove":
                        result = chat.remove(account_id, room, payload)
                    elif operation == "report":
                        result = LiveChatReports(connection).submit(account_id, room, payload)
                    else:
                        result = chat.send(account_id, room, payload)
                connection.commit()
                return self._response(start_response, "200 OK", result)
            if live_slot_route:
                if self._header(environ,"Authorization") or not authorized_edge(self._header(environ,"X-Mobster-Live-Edge-Token")):
                    raise PermissionError("trusted edge authentication required")
                if environ.get("QUERY_STRING",""):
                    raise ValueError("live slot does not accept query parameters")
                from .live_rotation import edge_slot
                connection=self.connection_factory()
                with connection.cursor() as cur:
                    result=edge_slot(cur,self._read_json(environ))
                connection.commit()
                return self._response(start_response,"200 OK",result)
            if live_cleanup_match:
                if self._header(environ, "Authorization") or not authorized_edge(self._header(environ, "X-Mobster-Live-Edge-Token")):
                    raise PermissionError("trusted edge authentication required")
                if environ.get("QUERY_STRING", ""):
                    raise ValueError("live cleanup does not accept query parameters")
                payload = self._read_json(environ)
                connection = self.connection_factory()
                result = LiveRoomControl(connection).edge_cleanup(live_cleanup_match.group(1), payload)
                connection.commit()
                return self._response(start_response, "200 OK", result)
            if live_grant_route:
                revoke_only=live_grant_match and live_grant_match.group(3)=="revoke"
                if not revoke_only and (not live_control_enabled() or not live_grants_enabled()):
                    return self._response(start_response, "503 Service Unavailable",
                        self._problem(request_id, 503, "native_live_unavailable", "Native Live grants unavailable"))
                if live_edge_match:
                    if self._header(environ, "Authorization") or not authorized_edge(self._header(environ, "X-Mobster-Live-Edge-Token")):
                        raise PermissionError("trusted edge authentication required")
                elif not account_id:
                    raise PermissionError("sign-in required")
                if environ.get("QUERY_STRING", ""):
                    raise ValueError("live grant routes do not accept query parameters")
                payload = self._read_json(environ)
                connection = self.connection_factory()
                grants = LiveGrantService(connection)
                if live_edge_match:
                    if set(payload) != {"purpose", "grant"}:
                        raise ValueError("invalid authorization request")
                    route_purpose = live_edge_match.group(2)
                    if route_purpose is not None and payload["purpose"] != route_purpose:
                        raise ValueError("authorization purpose does not match route")
                    result = grants.check(live_edge_match.group(1), payload["purpose"], payload["grant"])
                else:
                    room, role, operation = live_grant_match.groups()
                    session_token=self._header(environ,"Authorization").split()[1]
                    if operation == "renew":
                        if role != "view" or set(payload) != {"grant"}:
                            raise ValueError("only exact viewer leases may renew")
                        result = grants.renew_view(account_id, room, payload["grant"], session_token=session_token)
                    elif payload == {"mode": "native_camera"} and role == "publish" and operation == "issue":
                        result = grants.issue(account_id, room, role, native_camera=True, session_token=session_token)
                    elif set(payload) == {"grant"} and operation == "revoke":
                        result = grants.revoke(account_id, room, role, grant=payload["grant"]) if isinstance(payload["grant"], str) else None
                        if result is None:
                            raise ValueError("invalid grant credential")
                    elif payload:
                        raise ValueError("invalid grant request")
                    else:
                        result = grants.issue(account_id, room, role, session_token=session_token) if operation == "issue" else grants.revoke(account_id, room, role)
                connection.commit()
                return self._response(start_response, "200 OK", result)
            if live_control_route:
                if not live_control_enabled() and not live_owner_match:
                    return self._response(start_response, "503 Service Unavailable",
                        self._problem(request_id, 503, "native_live_unavailable", "Native Live control unavailable"))
                if live_ingest_match:
                    if self._header(environ, "Authorization") or not authorized_ingest(self._header(environ, "X-Mobster-Ingest-Token")):
                        raise PermissionError("trusted ingest authentication required")
                elif not account_id:
                    raise PermissionError("sign-in required")
                if environ.get("QUERY_STRING", ""):
                    raise ValueError("live control does not accept query parameters")
                payload = {} if live_dashboard_route else self._read_json(environ)
                connection = self.connection_factory()
                control = LiveRoomControl(connection)
                if live_dashboard_route:
                    result = control.dashboard(account_id)
                elif live_schedule_route:
                    result = control.schedule(account_id, payload)
                elif live_owner_match:
                    if payload:
                        raise ValueError("owner action body must be empty")
                    result = control.owner_action(account_id, live_owner_match.group(1), live_owner_match.group(2))
                else:
                    result = control.ingest(live_ingest_match.group(1), payload)
                connection.commit()
                return self._response(start_response, "200 OK", result)
            if provider_batch_route:
                from .provider_batch import aggregate, enabled, QUOTA_KEY, rank_batch
                if not callable(environ.get(QUOTA_KEY)):
                    return self._response(start_response, "503 Service Unavailable", self._problem(
                        request_id, 503, "provider_batch_unavailable", "Provider aggregation unavailable", retryable=True))
                if not enabled():
                    return self._response(start_response, "503 Service Unavailable", self._problem(
                        request_id, 503, "provider_batch_disabled", "Provider aggregation not enabled"))
                if environ.get("QUERY_STRING", ""):
                    raise ValueError("provider batch does not accept query parameters")
                from .provider_batch import native_request, primary_enabled
                payload = self._read_json(environ)
                if payload.get("primary") is True and not primary_enabled():
                    return self._response(start_response, "503 Service Unavailable", self._problem(
                        request_id,503,"primary_provider_feed_disabled","Primary provider discovery not enabled"))
                native_query = native_request(payload)
                result = aggregate(self.cursor_secret, account_id, payload, environ[QUOTA_KEY])
                profile, catalogue = {}, {}
                if account_id and result["items"]:
                    try:
                        # Upstream calls have completed before acquiring a DB
                        # connection. A ranking-context failure cannot hide discovery.
                        connection = self.connection_factory()
                        repository = self.repository_factory(connection, self.cursor_secret)
                        profile, catalogue = repository.provider_ranking_profile(account_id)
                    except Exception:
                        self._rollback(connection)
                        profile, catalogue = {}, {}
                if payload.get("primary") is True:
                    from .provider_batch import filter_hidden_creators
                    result = filter_hidden_creators(result, profile)
                if result["items"]:
                    try:
                        result = rank_batch(result, profile, catalogue)
                    except Exception:
                        # Preserve every provider page and continuation on optional
                        # ranking failure; the existing round robin is the fallback.
                        result["ranking"] = "provider_order"
                if native_query is not None:
                    from .recommendation.service import joint_discovery_order
                    result["nativeMusic"] = {"status":"unavailable"}
                    try:
                        permitted, _ = environ[QUOTA_KEY]("native_music")
                        if not permitted:
                            result["nativeMusic"] = {"status":"rate_limited"}
                        else:
                            if connection is None:
                                connection = self.connection_factory()
                            repository = self.repository_factory(connection, self.cursor_secret)
                            native = repository.get_ranked_feed(
                                feed_session_token=self._header(environ,"X-Feed-Session") or None,
                                account_id=account_id,surface="music",limit=30,music_query=native_query)
                            self._annotate_music_downloads(connection,native,account_id)
                            # Native playback still requires the standard per-track grant.
                            self._annotate_music_artwork(connection,native,account_id)
                            connection.commit()
                            result["nativeMusic"] = dict(native,status="ok")
                            result["jointOrder"] = joint_discovery_order(native["items"],result["items"],
                                profile,query=native_query,interaction_catalogue=catalogue)
                    except InvalidFeedSession:
                        self._rollback(connection)
                        result["nativeMusic"] = {"status":"invalid_session"}
                    except Exception:
                        self._rollback(connection)
                        # Retain a committed native page even if optional joint ranking fails.
                        if result["nativeMusic"]["status"] == "ok":
                            result["jointOrder"] = ([{"kind":"native","id":x["contentId"]} for x in result["nativeMusic"]["items"]]
                                + [{"kind":"external","id":x["id"],"laneKey":x["laneKey"]} for x in result["items"]])
                return self._response(start_response, "200 OK", result)
            if video_provider_route:
                from .feed_continuation import InvalidContinuation
                raw = environ.get("QUERY_STRING", "")
                if len(raw) > 8192:
                    raise ValueError("query too long")
                query = parse_qs(raw, keep_blank_values=True, max_num_fields=4, errors="strict")
                if set(query) - {"q", "surface", "cursor", "session"} or any(len(v) != 1 for v in query.values()):
                    raise ValueError("invalid provider query")
                surface = query.get("surface", ["music" if provider_name == "openverse" else "home"])[0]
                try:
                    result = discover_provider(provider_name, self.cursor_secret, account_id, surface=surface,
                        term=query.get("q", [""])[0], cursor=query.get("cursor", [None])[0],
                        session=query.get("session", [None])[0])
                except UnsupportedProviderSurface:
                    return self._response(start_response, "422 Unprocessable Entity", self._problem(
                        request_id, 422, "provider_surface_unsupported", "Provider does not support this surface"))
                except InvalidContinuation:
                    return self._response(start_response, "400 Bad Request", self._problem(
                        request_id, 400, "invalid_cursor", "Invalid or expired continuation"))
                except ProviderUnavailable:
                    return self._response(start_response, "503 Service Unavailable", self._problem(
                        request_id, 503, "music_provider_unavailable" if provider_name == "openverse" else "video_provider_unavailable",
                        "Provider unavailable", retryable=True))
                return self._response(start_response, "200 OK", result)
            if music_open_route:
                from .open_music_discovery import search_open_music, OpenMusicUnavailable
                from .feed_continuation import ProviderContinuation, InvalidContinuation
                query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True, max_num_fields=3)
                if set(query) - {"q", "page", "cursor"} or any(len(v) != 1 for v in query.values()) or (
                        "page" in query and "cursor" in query):
                    raise ValueError("invalid open music query")
                term = " ".join(query.get("q", [""])[0].split())
                if not 2 <= len(term) <= 100:
                    raise ValueError("invalid open music query")
                codec = ProviderContinuation(self.cursor_secret)
                scope = codec.scope("openverse", "music", term.casefold(), account_id)
                try:
                    page = codec.resolve(query["cursor"][0], scope) if "cursor" in query else int(query.get("page", ["1"])[0])
                except InvalidContinuation:
                    return self._response(start_response, "400 Bad Request",
                        self._problem(request_id, 400, "invalid_cursor", "Invalid or expired continuation"))
                try:
                    result = dict(search_open_music(term, page))
                except OpenMusicUnavailable:
                    return self._response(start_response, "503 Service Unavailable",
                        self._problem(request_id, 503, "music_provider_unavailable", "Open music source unavailable"))
                following = result.get("nextPage")
                next_cursor = codec.issue(scope, following) if type(following) is int and page < following <= 5 else None
                result.update(nextCursor=next_cursor, hasMore=next_cursor is not None)
                return self._response(start_response, "200 OK", result)
            topic_cache = self.public_topic_cache if path == "/topics" and not environ.get("QUERY_STRING") else None
            # The existing bearer validation above remains authoritative. A hit
            # can avoid the taxonomy query, never the authentication checks.
            if topic_cache is not None:
                from .privacy_tracing import trace_stage
                with trace_stage("public_topics.cache_read"):
                    cached_topics = topic_cache.read()
                if cached_topics is not None:
                    return self._response(start_response, "200 OK", cached_topics)
            connection = self.connection_factory()
            from .read_query_budget import apply_read_query_budget
            apply_read_query_budget(connection, path, method)
            repository = self.repository_factory(connection, self.cursor_secret)

            if music_creator_route:
                query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                if set(query) - {"q", "cursor", "limit"} or any(len(v) != 1 for v in query.values()):
                    raise ValueError("invalid creator query")
                cursor = query.get("cursor", [None])[0]
                if cursor is not None and len(cursor) > 4096:
                    raise ValueError("cursor too long")
                result = repository.music_creators(account_id, limit=int(query.get("limit", ["30"])[0]),
                    cursor=cursor, query=query.get("q", [""])[0])
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if music_playlist_route:
                if not account_id:
                    raise PermissionError("sign-in required")
                if method == "GET":
                    result = repository.music_playlists(account_id)
                else:
                    result = repository.change_music_playlist(account_id, self._read_json(environ),
                        self._header(environ, "X-Feed-Session") or None)
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if music_library_match or music_playlist_tracks_match:
                if not account_id:
                    raise PermissionError("sign-in required")
                query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                if set(query) - {"limit", "cursor"} or any(len(v) != 1 for v in query.values()):
                    raise ValueError("invalid library query")
                limit = int(query.get("limit", ["30"])[0])
                cursor = query.get("cursor", [None])[0]
                if cursor is not None and len(cursor) > 4096:
                    raise ValueError("cursor too long")
                kwargs = {"playlist_id": music_playlist_tracks_match.group(1)} if music_playlist_tracks_match else {}
                result = repository.get_music_library("playlist" if music_playlist_tracks_match else music_library_match.group(1),
                    account_id=account_id, feed_session_token=self._header(environ, "X-Feed-Session") or None,
                    limit=limit, cursor=cursor, **kwargs)
                self._annotate_music_downloads(connection, result, account_id)
                self._annotate_music_artwork(connection, result, account_id)
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if music_policy_match or music_policy_queue:
                from .music_offline_policy import listener_downloads_enabled, change_permission, pending_permissions, owner_permission
                if not listener_downloads_enabled():
                    return self._response(start_response, "503 Service Unavailable",
                        self._problem(request_id, 503, "download_policy_unavailable", "Download policy unavailable"))
                if not account_id:
                    raise PermissionError("sign-in required")
                if environ.get("QUERY_STRING", ""):
                    raise ValueError("download policy does not accept query parameters")
                if music_policy_queue:
                    result = pending_permissions(connection, account_id)
                elif method == "GET":
                    result = owner_permission(connection, account_id, music_policy_match.group(1))
                else:
                    result = change_permission(connection, account_id, music_policy_match.group(1), self._read_json(environ))
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if music_eligibility_match:
                if not account_id:
                    raise PermissionError("sign-in required")
                if environ.get("QUERY_STRING", ""):
                    raise ValueError("eligibility does not accept query parameters")
                content_id = str(uuid.UUID(music_eligibility_match.group(1)))
                result = {"items": [{"contentId": content_id, "mediaType": "audio", "sourceType": "catalogue_asset"}]}
                self._annotate_music_downloads(connection, result, account_id)
                connection.commit()
                return self._response(start_response, "200 OK", {
                    "contentId": content_id, "downloadAllowed": result["items"][0]["downloadAllowed"]})

            if music_download_match:
                if not account_id:
                    raise PermissionError("sign-in required")
                if environ.get("QUERY_STRING", ""):
                    raise ValueError("download does not accept query parameters")
                content_id = str(uuid.UUID(music_download_match.group(1)))
                resolver = getattr(self.media_delivery, "resolve_music_download", None)
                result = resolver(connection, content_id, account_id) if callable(resolver) else None
                if result is None:
                    return self._response(start_response, "404 Not Found", self._problem(
                        request_id, 404, "download_unavailable", "Music download unavailable"))
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if music_playback_match:
                token = self._header(environ, "X-Feed-Session")
                if not token:
                    raise InvalidFeedSession("X-Feed-Session is required")
                content_id = str(uuid.UUID(music_playback_match.group(1)))
                result = repository.get_music_playback(token, content_id, account_id, self.media_delivery)
                if result is None:
                    return self._response(start_response, "404 Not Found", self._problem(request_id, 404, "media_unavailable", "Music unavailable"))
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_preview_route:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .moderation_dashboard import preview_asset
                result = preview_asset(connection,account_id,preview_match.group(1),self.upload_storage)
                if result is None:
                    return self._response(start_response,"503 Service Unavailable",
                        self._problem(request_id,503,"preview_unavailable","Preview unavailable"))
                connection.commit()
                return self._response(start_response,"200 OK",result)

            if is_review_access_route or is_safety_queue_route:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .moderation_dashboard import review_access, safety_queue
                if is_review_access_route:
                    result = review_access(connection, account_id)
                    from .music_offline_policy import listener_downloads_enabled
                    if result.get("rights") and listener_downloads_enabled():
                        result["musicOfflineReview"] = True
                else:
                    query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                    if set(query) - {"limit"} or any(len(v) != 1 for v in query.values()):
                        raise ValueError("invalid safety query")
                    result = safety_queue(connection, account_id, limit=int(query.get("limit", ["25"])[0]))
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_report_route or is_report_review_route or is_withdraw_route:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .report_service import submit_report, report_queue, review_report, withdraw_post
                if is_report_route:
                    result = submit_report(connection,account_id,self._read_json(environ))
                elif path == "/me/posts/edit":
                    from .community_service import edit_caption
                    result = edit_caption(connection, account_id, self._read_json(environ))
                elif path == "/me/content/delete":
                    from .report_service import delete_owned_content
                    result = delete_owned_content(connection,account_id,self._read_json(environ))
                elif is_withdraw_route:
                    result = withdraw_post(connection,account_id,self._read_json(environ))
                elif method == "GET":
                    query = parse_qs(environ.get("QUERY_STRING",""),keep_blank_values=True)
                    if set(query) - {"limit"} or any(len(v) != 1 for v in query.values()):
                        raise ValueError("invalid report query")
                    result = report_queue(connection,account_id,limit=int(query.get("limit",["25"])[0]))
                else:
                    result = review_report(connection,account_id,self._read_json(environ))
                connection.commit()
                return self._response(start_response,"200 OK",result)

            if is_asset_grant or is_avatar_route:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .creator_assets import set_avatar, resolve_asset
                if path == "/me/avatar/draft":
                    from .profile_photo_draft import handle_photo_draft
                    result = handle_photo_draft(connection, account_id, self._read_json(environ))
                elif is_avatar_route:
                    result = set_avatar(connection, account_id, self._read_json(environ))
                else:
                    result = resolve_asset(connection, account_id, asset_grant_match.group(1), self.media_delivery,
                        **native_media_options(environ.get("QUERY_STRING", ""), self.cursor_secret))
                    if result is None:
                        return self._response(start_response, "503 Service Unavailable",
                            self._problem(request_id, 503, "media_unavailable", "Media unavailable"))
                if (is_asset_grant and environ.get("QUERY_STRING") == "thumbnail=1"
                        and result.get("mediaType") == "video" and not result.get("thumbnailUrl")):
                    # Internal WSGI hint, populated only after the authenticated
                    # grant succeeded; the worker still checks exact ownership.
                    environ["mobster.requested_video_poster"] = (asset_grant_match.group(1), account_id)
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_social_text_policy:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .social_text import mention_policy
                result = mention_policy(connection, account_id,
                    self._read_json(environ,max_body_bytes=4096) if method == "POST" else None)
                connection.commit()
                return self._response(start_response,"200 OK",result)

            if is_account_search:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .relationship_service import search_accounts
                result = search_accounts(connection, account_id, self._read_json(environ))
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_block_route or is_relationship_read:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .relationship_service import set_block, public_profile, list_relationships
                if is_block_route:
                    result = set_block(connection, account_id, self._read_json(environ))
                    from .realtime_events import emit
                    emit(connection,account_id,"relationships")
                elif profile_match and profile_match.group(2) is None:
                    result = public_profile(connection, account_id, profile_match.group(1))
                else:
                    query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                    target = profile_match.group(1) if profile_match else account_id
                    kind = profile_match.group(2) if profile_match else "blocked"
                    allowed_query = {"limit", "cursor", "tab"} if kind == "media" else {"limit", "cursor"}
                    if set(query) - allowed_query or any(len(v) != 1 for v in query.values()):
                        raise ValueError("invalid relationship query")
                    if kind == "media":
                        from .profile_media import list_profile_media
                        result = list_profile_media(connection, account_id, target,
                            tab=query.get("tab", ["posts"])[0], limit=int(query.get("limit", ["20"])[0]),
                            cursor=query.get("cursor", [None])[0])
                    elif kind == "assets":
                        from .creator_assets import list_assets
                        from .community_service import annotate_posts
                        result = list_assets(connection, account_id, target,
                            limit=int(query.get("limit", ["20"])[0]), cursor=query.get("cursor", [None])[0])
                        annotate_posts(connection, account_id, result["items"])
                    elif kind == "posts":
                        from .community_service import list_text_posts
                        result = list_text_posts(connection, account_id, details=True, creator_id=target,
                            limit=int(query.get("limit", ["20"])[0]), cursor=query.get("cursor", [None])[0])
                    else:
                        result = list_relationships(connection, account_id, target, kind,
                            limit=int(query.get("limit", ["30"])[0]), cursor=query.get("cursor", [None])[0])
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_community_media_route:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .community_service import resolve_post_media
                result = resolve_post_media(connection, account_id, community_media_match.group(1), self.media_delivery,
                    position=int(community_media_match.group(2) or 0),
                    **native_media_options(environ.get("QUERY_STRING", ""), self.cursor_secret))
                if result is None:
                    return self._response(start_response, "503 Service Unavailable",
                        self._problem(request_id, 503, "media_unavailable", "Media unavailable"))
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if discussion_resolve:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .discussion_targets import resolve_discussion, discussion_count
                operation = discussion_count if path == "/community/discussions/count" else resolve_discussion
                result = operation(connection, account_id, self._read_json(environ))
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if gallery_submit or gallery_match:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .comment_gallery import (MAX_REQUEST_BYTES, submit_gallery_comment, gallery_grant,
                    moderator_attachment_grant)
                if gallery_submit:
                    result = submit_gallery_comment(connection, account_id,
                        self._read_json(environ, MAX_REQUEST_BYTES), self.upload_storage)
                elif gallery_match.group(1) == "moderation":
                    result = moderator_attachment_grant(connection, account_id, gallery_match.group(2),
                        self._read_json(environ), self.upload_storage, self.media_delivery)
                else:
                    result = gallery_grant(connection, account_id, gallery_match.group(2), self.upload_storage)
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_comment_route or is_comment_review_route:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .comment_service import list_comments, change_comment, moderation_queue, review_comment, focused_comment
                from .comment_gifs import GifProviderUnavailable
                if method == "GET":
                    query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                    allowed = {"limit"} if is_comment_review_route else {"postId", "limit", "cursor", "parentId", "focus"}
                    if set(query) - allowed or any(len(v) != 1 for v in query.values()):
                        raise ValueError("invalid comment query")
                    limit = int(query.get("limit", ["20"])[0])
                    if is_comment_review_route:
                        result = moderation_queue(connection, account_id, limit=limit)
                    elif set(query) == {"postId", "focus"}:
                        result = focused_comment(connection, account_id, query["postId"][0], query["focus"][0])
                    elif "focus" in query:
                        raise ValueError("invalid focused comment query")
                    else:
                        result = list_comments(connection, account_id, query.get("postId", [""])[0],
                                               parent_id=query.get("parentId", [None])[0],
                                               limit=limit, cursor=query.get("cursor", [None])[0])
                else:
                    payload = self._read_json(environ)
                    try:
                        if is_comment_review_route:
                            result = review_comment(connection, account_id, payload, storage=self.upload_storage)
                        else:
                            return self._social_write_response(start_response, environ, connection, account_id,
                                path, payload, change_comment, request_id)
                    except GifProviderUnavailable:
                        connection.rollback()
                        return self._response(start_response, "503 Service Unavailable",
                            self._problem(request_id, 503, "comment_gif_unavailable", "GIFs temporarily unavailable"))
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_post_share_route:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .notification_service import share_public_post
                result = share_public_post(connection,account_id,self._read_json(environ,max_body_bytes=1024))
                connection.commit()
                return self._response(start_response,"200 OK",result)

            if is_post_like_route:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .community_reactions import set_post_like
                return self._social_write_response(start_response,environ,connection,account_id,path,
                    self._read_json(environ),set_post_like,request_id)

            if is_follow_route:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .relationship_service import set_follow
                return self._social_write_response(start_response,environ,connection,account_id,path,
                    self._read_json(environ),set_follow,request_id)

            if is_notification_route:
                if not account_id:
                    raise PermissionError("sign-in is required")
                if path == "/me/notifications/devices":
                    from .push_devices import register, revoke, registration_status
                    if method not in {"GET", "POST"}:
                        return self._response(start_response, "405 Method Not Allowed",
                            self._problem(request_id, 405, "method_not_allowed", "Method Not Allowed"))
                    if environ.get("QUERY_STRING"):
                        raise ValueError("invalid device query")
                    match = re.fullmatch(r"Bearer\s+([^\s]+)", self._header(environ, "Authorization"), flags=re.IGNORECASE)
                    if not match:
                        raise PermissionError("sign-in is required")
                    if method == "GET":
                        result = registration_status(connection, account_id, match.group(1))
                        result["registrationEnabled"] = os.getenv("MOBSTER_NATIVE_PUSH_REGISTRATION_ENABLED", "false").lower() == "true"
                        result["deliveryEnabled"] = os.getenv("MOBSTER_NATIVE_PUSH_DELIVERY_ENABLED", "false").lower() == "true"
                        connection.commit()
                        return self._response(start_response, "200 OK", result)
                    payload = self._read_json(environ, max_body_bytes=8192)
                    if payload.get("action") == "revoke":
                        result = revoke(connection, account_id, match.group(1), payload)
                    else:
                        if os.getenv("MOBSTER_NATIVE_PUSH_REGISTRATION_ENABLED", "false").lower() != "true":
                            return self._response(start_response, "503 Service Unavailable",
                                self._problem(request_id, 503, "push_unavailable", "Push registration unavailable"))
                        result = register(connection, account_id, match.group(1), payload)
                    connection.commit()
                    return self._response(start_response, "200 OK", result)
                if path == "/me/notifications/preferences":
                    from .notification_preferences import preferences, change_preferences
                    if environ.get("QUERY_STRING"):
                        raise ValueError("invalid preference query")
                    result = preferences(connection, account_id) if method == "GET" else change_preferences(
                        connection, account_id, self._read_json(environ))
                    connection.commit()
                    return self._response(start_response, "200 OK", result)
                from .notification_service import inbox, change_notification, unread_count, notification_detail
                if method == "GET":
                    query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                    if set(query) == {"id"} and len(query["id"]) == 1:
                        result = notification_detail(connection, account_id, query["id"][0])
                        connection.commit()
                        return self._response(start_response, "200 OK", result)
                    if query == {"summary": ["1"]}:
                        result = unread_count(connection, account_id)
                        connection.commit()
                        return self._response(start_response, "200 OK", result)
                    if set(query) - {"limit", "cursor"} or any(len(v) != 1 for v in query.values()):
                        raise ValueError("invalid notification query")
                    result = inbox(connection, account_id, limit=int(query.get("limit", ["20"])[0]),
                                   cursor=query.get("cursor", [None])[0])
                else:
                    result = change_notification(connection, account_id, self._read_json(environ))
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if share_match:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .community_service import shared_post
                result = shared_post(connection, account_id, share_match.group(1))
                connection.commit()
                return self._response(start_response, "200 OK", result)
            if is_community_route:
                if not account_id:
                    raise PermissionError("sign-in is required")
                from .community_service import list_text_posts
                query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                allowed = {"limit","cursor","tag","tagPrefix"} if path == "/community/posts" else {"limit","cursor"}
                if set(query) - allowed or any(len(v) != 1 for v in query.values()):
                    raise ValueError("invalid community query")
                if "tagPrefix" in query:
                    if set(query) != {"tagPrefix"}:
                        raise ValueError("invalid tag suggestion query")
                    from .social_text import hashtag_suggestions
                    result = hashtag_suggestions(connection,account_id,query["tagPrefix"][0])
                elif "tag" in query:
                    from .social_text import tagged_content
                    result = tagged_content(connection,account_id,query["tag"][0],
                        limit=int(query.get("limit",["20"])[0]),cursor=query.get("cursor",[None])[0])
                else:
                    result = list_text_posts(connection, account_id, details=True, own=path == "/me/posts",
                                             limit=int(query.get("limit", ["20"])[0]),
                                             cursor=query.get("cursor", [None])[0])
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_external_subscription_route:
                if account_id is None:
                    raise PermissionError("sign-in is required")
                from .external_subscriptions import list_subscriptions, change_subscription
                if method == "GET":
                    query=parse_qs(environ.get("QUERY_STRING",""),keep_blank_values=True)
                    if set(query)-{"after"} or any(len(v)!=1 for v in query.values()):
                        raise ValueError("invalid subscription query")
                    result=list_subscriptions(connection,account_id,query.get("after",[None])[0])
                else:
                    if environ.get("QUERY_STRING"):
                        raise ValueError("invalid subscription query")
                    result=change_subscription(connection,account_id,self._read_json(environ,max_body_bytes=4096))
                connection.commit()
                return self._response(start_response,"200 OK",result)

            if is_creator_suppression_route:
                if account_id is None:
                    raise PermissionError("sign-in is required")
                from .creator_suppression_service import get_suppressions, change_suppressions
                result = (get_suppressions(connection, account_id) if method == "GET" else
                          change_suppressions(connection, account_id, self._read_json(environ)))
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_engagement_sync_route:
                if account_id is None:
                    raise PermissionError("sign-in is required")
                from .engagement_sync_service import get_state, change_state, SyncConflict, SyncDisabled
                if method == "GET":
                    result = get_state(connection, account_id)
                else:
                    try:
                        result = change_state(connection, account_id, self._read_json(environ))
                    except (SyncConflict, SyncDisabled) as exc:
                        self._rollback(connection)
                        code = "sync_disabled" if isinstance(exc, SyncDisabled) else "sync_conflict"
                        return self._response(start_response, "409 Conflict",
                                              self._problem(request_id, 409, code, str(exc)))
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_library_route:
                if account_id is None:
                    raise PermissionError("sign-in is required")
                from .library_service import (list_entries, get_entry, change_entry, change_entry_once, reaction_state,
                    LibraryLimitReached, LibraryMutationConflict, LibraryMutationReceiptLimit)
                if is_library_state_route:
                    if method != "POST":
                        return self._response(start_response, "405 Method Not Allowed",
                                              self._problem(request_id, 405, "method_not_allowed", "Method Not Allowed"))
                    payload = self._read_json(environ)
                    if not isinstance(payload, dict) or set(payload) not in ({"url"}, {"url","publicReaction"}) or (
                            "publicReaction" in payload and payload["publicReaction"] is not True):
                        raise ValueError("video URL is required")
                    result = (reaction_state(connection, account_id, payload["url"], public_reaction=True)
                              if "publicReaction" in payload else reaction_state(connection, account_id, payload["url"]))
                    return self._response(start_response, "200 OK", result)
                kind = library_match.group(1)
                mutation_receipts_enabled = os.getenv("MOBSTER_LIBRARY_OUTBOX_ENABLED", "false").lower() == "true"
                if method == "GET":
                    query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                    if set(query) - {"limit", "cursor", "entryKey"} or any(len(v) != 1 for v in query.values()):
                        raise ValueError("invalid library query")
                    if "entryKey" in query:
                        if set(query) != {"entryKey"}:
                            raise ValueError("entry lookup cannot be paginated")
                        result = get_entry(connection, account_id, kind, query["entryKey"][0])
                    else:
                        result = list_entries(connection, account_id, kind,
                                              limit=int(query.get("limit", ["50"])[0]),
                                              cursor=query.get("cursor", [None])[0])
                        result["mutationReceiptsEnabled"] = mutation_receipts_enabled
                        from .social_mutation_receipts import enabled as social_receipts_enabled
                        result["socialMutationReceiptsEnabled"] = social_receipts_enabled()
                else:
                    try:
                        payload = self._read_json(environ)
                        mutation_id = self._header(environ, "Idempotency-Key")
                        if not mutation_id:
                            result = change_entry(connection, account_id, kind, payload)
                            replayed = False
                        else:
                            if not mutation_receipts_enabled:
                                self._rollback(connection)
                                return self._response(start_response, "503 Service Unavailable",
                                    self._problem(request_id, 503, "library_outbox_disabled", "Durable sync is unavailable"))
                            result, replayed = change_entry_once(connection, account_id, kind, payload, mutation_id)
                        if not replayed:
                            from .realtime_events import emit
                            emit(connection, account_id, "library")
                            if kind == "history" and payload.get("action") in {"clear", "remove"}:
                                from .engagement_sync_service import prune_watch_history
                                prune_watch_history(connection, account_id, payload.get("url"))
                    except LibraryMutationConflict:
                        self._rollback(connection)
                        return self._response(start_response, "409 Conflict",
                            self._problem(request_id, 409, "idempotency_conflict", "Mutation ID already used"))
                    except LibraryMutationReceiptLimit:
                        self._rollback(connection)
                        return self._response(start_response, "429 Too Many Requests",
                            self._problem(request_id, 429, "library_mutation_capacity", "Try again later"))
                    except LibraryLimitReached:
                        self._rollback(connection)
                        return self._response(start_response, "409 Conflict",
                                              self._problem(request_id, 409, "library_full", "Library collection is full"))
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_username_claim_route:
                if account_id is None:
                    raise PermissionError("sign-in is required")
                payload = self._read_json(environ)
                if set(payload) != {"username"}:
                    raise ValueError("username is required")
                from .creator_profile_service import claim_account_username
                result = claim_account_username(connection, account_id, payload["username"])
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_account_profile_route:
                if account_id is None:
                    raise PermissionError("sign-in is required")
                with connection.cursor() as cur:
                    cur.execute(
                        "SELECT account_id, username, display_name FROM fluxhub_account WHERE account_id = %s AND account_status = 'active'",
                        (account_id,),
                    )
                    row = cur.fetchone()
                if not row:
                    raise PermissionError("active Mobster account not found")
                result = {"accountId": str(row[0]), "username": "" if row[1].startswith("m_") else row[1], "displayName": row[2] or ("Mobster member" if row[1].startswith("m_") else row[1])}
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_my_profile_route:
                if account_id is None:
                    raise PermissionError("sign-in is required")
                from .creator_profile_service import get_account_profile, update_account_profile
                if method == "GET":
                    if parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True) == {"view": ["header"]}:
                        result = get_account_profile(connection, account_id, header_only=True)
                        connection.commit()
                        return self._conditional_metadata_response(start_response, environ, account_id, "/me/profile?view=header", result)
                    result = get_account_profile(connection, account_id)
                else:
                    payload = self._read_json(environ)
                    if set(payload) != {"displayName", "bio"}:
                        raise ValueError("displayName and bio are required")
                    result = update_account_profile(
                        connection, account_id,
                        display_name=payload["displayName"], bio=payload["bio"],
                    )
                    from .realtime_events import emit
                    emit(connection,account_id,"profile")
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_owner_uploads_route:
                if account_id is None:
                    raise PermissionError("sign-in is required to list uploads")
                from .owner_uploads_service import list_owner_uploads
                query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                if set(query) - {"limit"} or any(len(values) != 1 for values in query.values()):
                    raise ValueError("only one limit parameter is supported")
                raw_limit = query.get("limit", ["50"])[0]
                if not raw_limit.isdigit():
                    raise ValueError("limit must be an integer")
                result = list_owner_uploads(connection, account_id, limit=int(raw_limit))
                if self.creator_multipart_service is not None:
                    from .creator_owner_uploads import list_creator_publications, merge_owner_uploads
                    result = merge_owner_uploads(result,list_creator_publications(
                        connection,account_id,limit=int(raw_limit)),int(raw_limit))
                from .community_service import annotate_posts
                annotate_posts(connection, account_id, [item for item in result.get("items", [])
                    if item.get("contentId") and item.get("publicationState") == "published"
                    and item.get("visibility") == "public"])
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if factor_management_route:
                if account_id is None:
                    raise PermissionError("native sign-in is required")
                if self.factor_management is None:
                    raise FactorUnavailable("authenticator service unavailable")
                auth_match = re.fullmatch(r"Bearer\s+([^\s]+)", self._header(environ,"Authorization"), flags=re.IGNORECASE)
                if not auth_match:
                    raise PermissionError("native sign-in is required")
                token=auth_match.group(1)
                service=self.factor_management
                if method=="GET":
                    if environ.get("QUERY_STRING"):
                        raise ValueError("invalid authenticator status query")
                    result=service.status(connection,account_id,token)
                else:
                    payload=self._read_json(environ,max_body_bytes=8192)
                    if path.endswith("/confirm"):
                        if set(payload)!={"enrollmentId","code"}:
                            raise ValueError("enrollmentId and code required")
                        result=service.confirm(connection,account_id,token,payload["enrollmentId"],payload["code"])
                    elif payload:
                        raise ValueError("request body must be empty")
                    elif path.endswith("/enroll"):
                        result=service.begin(connection,account_id,token)
                    elif path.endswith("/disable"):
                        result=service.disable(connection,account_id,token)
                    else:
                        result=service.regenerate_backups(connection,account_id,token)
                connection.commit()
                if result is None:
                    return self._response(start_response,"401 Unauthorized",
                        self._problem(request_id,401,"invalid_factor","Invalid or expired authenticator proof"))
                return self._response(start_response,"200 OK",result)
            if is_account_security_route:
                if account_id is None:
                    raise PermissionError("sign-in is required")
                if self.passkey_service is None:
                    return self._response(
                        start_response, "503 Service Unavailable",
                        self._problem(request_id, 503, "passkey_unavailable",
                                      "Credential service is not configured", retryable=True),
                    )
                if is_credentials_route:
                    result = self.passkey_service.list_credentials(connection, account_id)
                    connection.commit()
                    return self._response(start_response, "200 OK", result)
                authorization = self._header(environ, "Authorization")
                auth_match = re.fullmatch(r"Bearer\s+([^\s]+)", authorization, flags=re.IGNORECASE)
                if not auth_match:
                    raise PermissionError("invalid authorization header")
                result = self.passkey_service.revoke_credential(
                    connection, account_id, auth_match.group(1), passkey_revoke_match.group(1)
                )
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if is_auth_route:
                if self.auth_service is None:
                    return self._response(
                        start_response, "503 Service Unavailable",
                        self._problem(request_id, 503, "identity_unavailable",
                                      "Identity service unavailable", retryable=True),
                    )
                payload = self._read_json(environ, max_body_bytes=8192) if path.startswith("/auth/totp/") else self._read_json(environ)
                factor_capable = self._header(environ, "X-Mobster-Authenticator") == "1"
                if factor_recovery_route:
                    if account_id is not None:
                        raise ValueError("already signed in")
                    if self.factor_management is None:
                        raise FactorUnavailable("authenticator recovery unavailable")
                    service=self.factor_management
                    if path.endswith("/recovery/options"):
                        if set(payload)!={"challenge","bindingToken"}:
                            raise ValueError("challenge and bindingToken required")
                        result=service.begin_recovery(connection,payload["challenge"],payload["bindingToken"])
                    elif path.endswith("/recovery/verify"):
                        if set(payload)!={"challenge","bindingToken","code"}:
                            raise ValueError("challenge, bindingToken and code required")
                        result=service.prove_recovery(connection,payload["challenge"],payload["bindingToken"],payload["code"])
                    elif path.endswith("/reset/options"):
                        if set(payload)!={"resetTicket"}:
                            raise ValueError("resetTicket required")
                        result=service.start_reset(connection,payload["resetTicket"])
                    else:
                        if set(payload)!={"resetTicket","enrollmentId","code"}:
                            raise ValueError("resetTicket, enrollmentId and code required")
                        result=service.finish_reset(connection,payload["resetTicket"],payload["enrollmentId"],payload["code"])
                    connection.commit()
                    if result is None:
                        return self._response(start_response,"401 Unauthorized",
                            self._problem(request_id,401,"invalid_factor_recovery","Invalid or expired recovery proof"))
                    return self._response(start_response,"200 OK",result)
                if path == "/auth/totp/verify":
                    if account_id is not None:
                        raise ValueError("already signed in")
                    if set(payload) != {"challenge", "bindingToken", "code"}:
                        raise ValueError("challenge, bindingToken and code required")
                    if self.factor_login is None:
                        raise FactorUnavailable("authenticator verification unavailable")
                    result = self.factor_login.complete(connection, payload["challenge"], payload["bindingToken"],
                                                        payload["code"], self._header(environ, "X-Device-Label"))
                    connection.commit()  # Includes failed attempt counters.
                    if result is None:
                        return self._response(start_response, "401 Unauthorized",
                            self._problem(request_id,401,"invalid_factor","Invalid or expired authenticator proof"))
                    return self._response(start_response,"200 OK",result)
                signup_gate = self.email_signup_required or self.phone_signup_required
                signup_service = (self.email_signup_service if self.email_signup_required else
                                  self.phone_signup_service if self.phone_signup_required else None)
                if is_email_signup_route or is_phone_signup_route:
                    if account_id is not None:
                        raise ValueError("already signed in")
                    route_service = (self.email_signup_service if is_email_signup_route and self.email_signup_required else
                                     self.phone_signup_service if is_phone_signup_route and self.phone_signup_required and not self.email_signup_required else None)
                    if route_service is None:
                        if is_email_signup_route:
                            raise EmailUnavailable("email verification is not configured")
                        raise SmsUnavailable("mobile verification is not configured")
                    if path.endswith("/send"):
                        identity_field = "email" if is_email_signup_route else "phoneNumber"
                        if set(payload) != {identity_field, "requestId"}:
                            raise ValueError(identity_field + " and requestId are required")
                        prepared = route_service.reserve(connection, payload[identity_field], payload["requestId"])
                        connection.commit()  # Charge the rate budget before any external send.
                        try:
                            route_service.send_reserved(connection, prepared)
                        except (SmsUnavailable, EmailUnavailable):
                            connection.commit()  # Persist invalidation of the unsuccessful delivery.
                            raise
                        connection.commit()
                        return self._response(start_response, "202 Accepted", {"accepted": True})
                    if set(payload) != {"requestId", "code"}:
                        raise ValueError("requestId and code are required")
                    proof = route_service.verify(connection, payload["requestId"], payload["code"])
                    connection.commit()  # Persist even failed attempts.
                    if proof is None:
                        return self._response(start_response, "400 Bad Request",
                            self._problem(request_id, 400, "invalid_email_code" if is_email_signup_route else "invalid_sms_code",
                                          "Invalid or expired verification code"))
                    return self._response(start_response, "200 OK", {"signupTicket": proof})
                # Both credential methods and the old direct signup verify route
                # require proof once the gate is enabled, even for old clients.
                if signup_gate and (is_auth_account_route or path == "/auth/passkeys/signup/verify") and signup_service is None:
                    if self.email_signup_required:
                        raise EmailUnavailable("email verification is not configured")
                    raise SmsUnavailable("mobile verification is not configured")
                if path == "/auth/usernames/availability":
                    # Existing accounts can still check/claim usernames after sign-in.
                    if self.email_signup_required and account_id is None:
                        if signup_service is None:
                            raise EmailUnavailable("email verification is not configured")
                        if "signupTicket" not in payload:
                            raise SignupProofRequired("verify your email first")
                        if set(payload) != {"username", "signupTicket"}:
                            raise ValueError("username and signupTicket are required")
                        with connection.cursor() as cursor:
                            signup_service.require_ticket(cursor, payload["signupTicket"])
                    elif set(payload) != {"username"}:
                        raise ValueError("username is required")
                    from .creator_profile_service import username_availability
                    result = username_availability(connection, payload["username"])
                    if account_id is None and signup_gate:
                        from .signup_privacy import private_signup_available
                        with connection.cursor() as cursor:
                            result["privateAccounts"] = private_signup_available(cursor)
                    return self._response(start_response, "200 OK", result)
                if path in {"/auth/confirm", "/auth/password"}:
                    if account_id is None:
                        raise PermissionError("sign-in is required")
                    token = self._header(environ, "Authorization").split()[1]
                    if path == "/auth/confirm":
                        if set(payload) != {"proofToken"}:
                            raise ValueError("a fresh sign-in is required")
                        result = self.auth_service.confirm_session(connection, account_id, token, payload["proofToken"])
                    else:
                        if set(payload) != {"password"}:
                            raise ValueError("password is required")
                        result = self.auth_service.change_password(connection, account_id, token, payload["password"])
                    connection.commit()
                    return self._response(start_response, "200 OK", result)
                if migration or path == "/auth/passkeys/signup/verify":
                    if self.passkey_service is None:
                        return self._response(start_response, "503 Service Unavailable",
                                              self._problem(request_id, 503, "passkey_unavailable", "Passkeys unavailable"))
                    if migration:
                        match = re.fullmatch(r"Bearer\s+([^\s]+)", self._header(environ, "Authorization"), flags=re.IGNORECASE)
                        if not match or not self.verify_migration:
                            raise PermissionError("verify your existing account")
                        account_id = self.verify_migration(connection, match.group(1))
                    elif account_id is not None:
                        raise ValueError("use your account to add a passkey")
                    if path.endswith("/options"):
                        if payload:
                            raise ValueError("request body must be empty")
                        result = self.passkey_service.begin_signup(connection, account_id)
                    else:
                        signup_kwargs = {}
                        verify_fields = {"challengeId", "credential"}
                        if not migration and "accountMode" in payload:
                            verify_fields.add("accountMode")
                            signup_kwargs["account_mode"] = payload["accountMode"]
                        if not migration and signup_gate:
                            if "signupTicket" not in payload:
                                raise SignupProofRequired("verify your signup identity first")
                            if set(payload) != verify_fields | {"signupTicket"}:
                                raise ValueError("challengeId, credential and signupTicket are required")
                            signup_kwargs.update(signup_service=signup_service, signup_ticket=payload["signupTicket"])
                        elif set(payload) != verify_fields:
                            raise ValueError("challengeId and credential are required")
                        result = self.passkey_service.complete_registration(
                            connection, account_id, None, payload["challengeId"], payload["credential"],
                            purpose="migration" if migration else "signup",
                            device_label=self._header(environ, "X-Device-Label"), **signup_kwargs)
                    connection.commit()
                    return self._response(start_response, "200 OK", result)
                if is_auth_account_route:
                    if account_id is not None:
                        raise ValueError("already signed in")
                    signup_kwargs = {}
                    allowed_fields = {"username", "credentialMethod", "password", "accountMode"}
                    if signup_gate:
                        if "signupTicket" not in payload:
                            raise SignupProofRequired("verify your signup identity first")
                        allowed_fields.add("signupTicket")
                        signup_kwargs = {"signup_service": signup_service, "signup_ticket": payload["signupTicket"]}
                    if set(payload) - allowed_fields:
                        raise ValueError("unsupported account creation field")
                    method_name = payload.get("credentialMethod")
                    if "accountMode" in payload:
                        from .signup_privacy import validate_signup_mode
                        with connection.cursor() as cursor:
                            validate_signup_mode(cursor, payload["accountMode"])
                    if method_name == "passkey":
                        if set(payload) - (allowed_fields - {"password"}):
                            raise ValueError("passkey signup accepts only username and credentialMethod")
                        if self.passkey_service is None:
                            return self._response(
                                start_response, "503 Service Unavailable",
                                self._problem(request_id, 503, "passkey_unavailable",
                                              "Passkey service is not configured", retryable=True),
                            )
                        result = self.passkey_service.begin_signup(connection, username=payload.get("username"),
                            **signup_kwargs) if signup_gate else self.passkey_service.begin_signup(connection)
                        connection.commit()
                        return self._response(start_response, "200 OK", result)
                    elif method_name == "password":
                        if "accountMode" in payload:
                            signup_kwargs["account_mode"] = payload["accountMode"]
                        if "password" not in payload:
                            raise ValueError("password signup requires username, credentialMethod and password")
                        if not isinstance(payload.get("password"), str):
                            raise ValueError("password is required")
                        result = self.auth_service.create_password_account(
                            connection, payload.get("username"), payload["password"],
                            self._header(environ, "X-Device-Label"), **signup_kwargs,
                        )
                    else:
                        raise ValueError("credentialMethod must be password or passkey")
                    connection.commit()
                    return self._response(start_response, "201 Created", result)
                if is_recovery_contacts_route:
                    if account_id is None:
                        raise PermissionError("sign-in is required")
                    if set(payload) != {"email"}:
                        raise ValueError("email is required")
                    if self.recovery_service is None:
                        return self._response(
                            start_response, "503 Service Unavailable",
                            self._problem(request_id, 503, "recovery_unavailable",
                                          "Recovery email service is not configured", retryable=True),
                        )
                    authorization = self._header(environ, "Authorization")
                    auth_match = re.fullmatch(r"Bearer\s+([^\s]+)", authorization, flags=re.IGNORECASE)
                    if not auth_match:
                        raise PermissionError("invalid authorization header")
                    prepared = self.recovery_service.prepare_verification(
                        connection, account_id, auth_match.group(1), payload["email"]
                    )
                    connection.commit()
                    try:
                        self.recovery_service.deliver_verification(prepared)
                    except RecoveryDeliveryUnavailable:
                        return self._response(
                            start_response, "503 Service Unavailable",
                            self._problem(request_id, 503, "recovery_delivery_unavailable",
                                          "Recovery email could not be delivered", retryable=True),
                        )
                    return self._response(start_response, "202 Accepted", {"accepted": True})
                if is_recovery_consume_route:
                    if set(payload) != {"token"} or self.recovery_service is None:
                        if self.recovery_service is None:
                            return self._response(
                                start_response, "503 Service Unavailable",
                                self._problem(request_id, 503, "recovery_unavailable",
                                              "Recovery email service is not configured", retryable=True),
                            )
                        raise ValueError("token is required")
                    result = self.recovery_service.consume_verification(connection, payload["token"])
                    connection.commit()
                    return self._response(start_response, "200 OK", result)
                if is_auth_logout_route:
                    if payload or account_id is None:
                        raise PermissionError("sign-in is required")
                    authorization = self._header(environ, "Authorization")
                    match = re.fullmatch(r"Bearer\s+([^\s]+)", authorization, flags=re.IGNORECASE)
                    if not match:
                        raise PermissionError("invalid authorization header")
                    revoked = self.auth_service.revoke_session(connection, match.group(1))
                    connection.commit()
                    return self._response(start_response, "200 OK", {"revoked": bool(revoked)})
                if is_auth_username_session_route:
                    if set(payload) != {"username", "password"}:
                        raise ValueError("username and password are required")
                    kwargs = {"factor_login":self.factor_login,"factor_capable":True} if factor_capable else {}
                    result = self.auth_service.create_username_session(
                        connection, payload["username"], payload["password"],
                        self._header(environ, "X-Device-Label"), **kwargs
                    )
                    connection.commit()
                    return self._response(start_response, "202 Accepted" if result.get("mfaRequired") else "200 OK", result)
                if is_passkey_route:
                    if self.passkey_service is None:
                        return self._response(
                            start_response, "503 Service Unavailable",
                            self._problem(request_id, 503, "passkey_unavailable",
                                          "Passkey service is not configured", retryable=True),
                        )
                    if path == "/auth/passkeys/registration/options":
                        if account_id is None:
                            raise PermissionError("sign-in is required")
                        if payload:
                            raise ValueError("request body must be an empty object")
                        auth_match = re.fullmatch(r"Bearer\s+([^\s]+)", self._header(environ, "Authorization"), flags=re.IGNORECASE)
                        if not auth_match:
                            raise PermissionError("sign-in is required")
                        result = self.passkey_service.begin_registration(connection, account_id, auth_match.group(1))
                        connection.commit()
                        return self._response(start_response, "200 OK", result)
                    if path == "/auth/passkeys/registration/verify":
                        if account_id is None:
                            raise PermissionError("sign-in is required")
                        if set(payload) - {"challengeId", "credential", "displayName"} or not {"challengeId", "credential"} <= set(payload):
                            raise ValueError("challengeId and credential are required")
                        auth_match = re.fullmatch(r"Bearer\s+([^\s]+)", self._header(environ, "Authorization"), flags=re.IGNORECASE)
                        if not auth_match:
                            raise PermissionError("sign-in is required")
                        result = self.passkey_service.complete_registration(
                            connection, account_id, auth_match.group(1), payload["challengeId"],
                            payload["credential"], payload.get("displayName"),
                        )
                        connection.commit()
                        return self._response(start_response, "201 Created", result)
                    if path == "/auth/passkeys/authentication/options":
                        if set(payload) - {"username"}:
                            raise ValueError("unsupported authentication field")
                        result = self.passkey_service.begin_authentication(connection, payload.get("username"))
                        connection.commit()
                        return self._response(start_response, "200 OK", result)
                    if set(payload) != {"challengeId", "credential"}:
                        raise ValueError("challengeId and credential are required")
                    kwargs = {"factor_login":self.factor_login,"factor_capable":True} if factor_capable else {}
                    result = self.passkey_service.complete_authentication(
                        connection, payload["challengeId"], payload["credential"],
                        self._header(environ, "X-Device-Label"), **kwargs
                    )
                    connection.commit()
                    return self._response(start_response, "202 Accepted" if result.get("mfaRequired") else "200 OK", result)
                if set(payload) != {"refreshToken"}:
                    raise ValueError("refreshToken is required")
                result = self.auth_service.rotate_refresh_token(
                    connection, payload["refreshToken"]
                )
                connection.commit()
                return self._response(start_response, "200 OK", result)

            if path == "/topics":
                from .privacy_tracing import trace_stage
                with trace_stage("public_topics.query"):
                    result = repository.list_public_topics()
            elif path == "/feed":
                query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                if set(query) - {"cursor", "topicId", "creatorId", "surface", "limit", "q"}:
                    raise ValueError("unsupported query parameter")
                def one(name, default=None):
                    values = query.get(name)
                    if not values:
                        return default
                    if len(values) != 1:
                        raise ValueError(name + " must be supplied once")
                    return values[0]

                surface = one("surface", "home")
                if surface not in _ALLOWED_SURFACES:
                    raise ValueError("unsupported feed surface")
                raw_limit = one("limit", "20")
                if not raw_limit.isdigit():
                    raise ValueError("limit must be an integer")
                limit = int(raw_limit)
                if not 1 <= limit <= 50:
                    raise ValueError("limit must be between 1 and 50")
                topic_id = one("topicId")
                creator_id = one("creatorId")
                for identifier in (topic_id, creator_id):
                    if identifier:
                        uuid.UUID(identifier)
                cursor = one("cursor")
                if cursor and len(cursor) > 4096:
                    raise ValueError("cursor is too long")
                token = self._header(environ, "X-Feed-Session") or None
                music_query = one("q")
                if music_query is not None and surface != "music":
                    raise ValueError("q requires music surface")
                if surface == "live":
                    if topic_id is not None or creator_id is not None:
                        raise ValueError("topic and creator filters are not supported for live rooms")
                    if os.environ.get("MOBSTER_NATIVE_LIVE_ENABLED", "").lower() != "true":
                        return self._response(start_response, "503 Service Unavailable",
                            self._problem(request_id, 503, "native_live_unavailable", "Native Live catalogue unavailable", retryable=True))
                    result = repository.get_live_feed(feed_session_token=token, account_id=account_id,
                                                      limit=limit, cursor=cursor)
                    connection.commit()
                    # Never route room metadata through the VOD media signer.
                    return self._response(start_response, "200 OK", result)
                search_args = {"music_query": music_query} if music_query is not None else {}
                if music_query is None and surface in {"home","shorts","music"} and not creator_id:
                    from .recommendation.service import coarse_language_hints
                    languages=coarse_language_hints(environ.get("HTTP_ACCEPT_LANGUAGE",""))
                    if languages:
                        search_args["preferred_languages"]=languages
                result = repository.get_ranked_feed(
                    feed_session_token=token,
                    account_id=account_id,
                    surface=surface,
                    limit=limit,
                    cursor=cursor,
                    topic_id=topic_id,
                    creator_id=creator_id,
                    **search_args,
                )
                if surface == "music":
                    self._annotate_music_downloads(connection, result, account_id)
                if surface in ("home", "shorts") and account_id:
                    from .community_service import annotate_posts
                    annotate_posts(connection, account_id, result.get("items", []))
                # Native Home/Shorts cards obtain a fresh authorized grant when
                # displayed. New clients may opt out of the unused eager grants
                # without changing ranking, exposure, or eligibility checks.
                # Older, music and Live clients keep their existing contracts.
                metadata_only = (surface in ("home", "shorts") and
                                 self._header(environ, "X-Mobster-Feed-Metadata-Only") == "1")
                # Media bytes stay private at rest. A configured adapter may issue
                # short-lived HTTPS delivery URLs only for published eligible assets.
                page_items = result.get("items", [])
                batch = None if metadata_only else getattr(self.media_delivery, "resolve_feed_page_urls", None)
                batch_urls = None
                if callable(batch):
                    requests = []
                    for index, item in enumerate(page_items):
                        asset = item.get("attachmentContentId") or item.get("contentId")
                        if not asset or item.get("mediaType") == "text":
                            continue
                        if surface == "music" and not item.get("hasThumbnail"):
                            continue
                        purposes = ("thumbnail",) if surface == "music" else ("media", "thumbnail")
                        requests.append((index, asset, item, purposes))
                    try:
                        batch_urls = batch(connection, requests, expires_in_seconds=300,
                                           account_id=account_id)
                        if not isinstance(batch_urls, dict):
                            batch_urls = {}
                    except Exception:
                        # Never retry a failed bulk authorization through another path.
                        batch_urls = {}
                for index, item in enumerate(page_items):
                    item["mediaUrl"] = None
                    item["thumbnailUrl"] = None
                    if metadata_only or self.media_delivery is None or item.get("mediaType") == "text":
                        continue
                    asset_id = item.get("attachmentContentId") or item.get("contentId")
                    if not asset_id:
                        continue
                    purposes = (("thumbnail", "thumbnailUrl"),) if surface == "music" else (
                        ("media", "mediaUrl"), ("thumbnail", "thumbnailUrl"))
                    if surface == "music" and not item.get("hasThumbnail"):
                        continue
                    # The platform adapter can reuse the same authorization and
                    # immutable object check for this item's inline media and poster.
                    # Retain compatibility with adapters exposing individual grants.
                    inline = getattr(self.media_delivery, "resolve_feed_asset_urls", None)
                    resolved_urls = None
                    if batch_urls is not None:
                        resolved_urls = batch_urls.get(index, {})
                        if not isinstance(resolved_urls, dict):
                            resolved_urls = {}
                    elif callable(inline):
                        try:
                            resolved_urls = inline(
                                connection, asset_id, purposes=tuple(p for p, _ in purposes),
                                expires_in_seconds=300, feed_item=item, account_id=account_id)
                            if not isinstance(resolved_urls, dict):
                                resolved_urls = {}
                        except Exception:
                            # Do not repeat authorization calls on an adapter failure.
                            resolved_urls = {}
                    for purpose, output_key in purposes:
                        try:
                            if resolved_urls is not None:
                                resolved = resolved_urls.get(purpose)
                            else:
                                resolver = getattr(self.media_delivery, "resolve_published_asset", None)
                                if not callable(resolver):
                                    break
                                resolved = resolver(
                                    connection, asset_id, purpose=purpose,
                                    expires_in_seconds=300, feed_item=item,
                                    account_id=account_id)
                            if isinstance(resolved, str) and len(resolved) <= 4096:
                                from urllib.parse import urlsplit
                                parsed = urlsplit(resolved)
                                if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password and not parsed.fragment:
                                    item[output_key] = resolved
                        except Exception:
                            # Feed metadata remains available; unavailable media is not
                            # replaced with an unsafe object key or a fabricated URL.
                            continue
            elif is_review_queue_route or is_content_review_queue_route or asset_rights_queue_route or asset_moderation_queue_route:
                if not account_id:
                    raise PermissionError("sign-in is required to access moderation review")
                query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                if set(query) - {"limit"}:
                    raise ValueError("unsupported query parameter")
                raw_limit = query.get("limit", ["25"])
                if len(raw_limit) != 1 or not raw_limit[0].isdigit():
                    raise ValueError("limit must be an integer")
                limit = int(raw_limit[0])
                result = (
                    repository.list_pending_social_post_rights_declarations(account_id, limit=limit)
                    if is_review_queue_route
                    else repository.list_pending_social_post_moderation(account_id, limit=limit)
                    if is_content_review_queue_route
                    else repository.list_pending_asset_rights_declarations(account_id, limit=limit)
                    if asset_rights_queue_route
                    else repository.list_pending_asset_moderation(account_id, limit=limit)
                )
            elif asset_rights_submit_route:
                if not account_id:
                    raise PermissionError("sign-in is required to submit asset rights")
                payload = self._read_json(environ)
                if set(payload) - {"rightsBasis", "rightsDetail", "statementVersion", "attested"}:
                    raise ValueError("unsupported asset rights declaration field")
                key = self._header(environ, "Idempotency-Key")
                if not key:
                    raise ValueError("Idempotency-Key is required")
                result = repository.submit_asset_rights_declaration(
                    account_id, asset_rights_match.group(1), idempotency_key=key,
                    rights_basis=payload.get("rightsBasis"), rights_detail=payload.get("rightsDetail", ""),
                    statement_version=payload.get("statementVersion", "2026-12-03"),
                    attested=payload.get("attested", False))
            elif asset_rights_review_route:
                if not account_id:
                    raise PermissionError("sign-in is required to review asset rights")
                payload = self._read_json(environ)
                if set(payload) - {"decision", "reviewNote"}:
                    raise ValueError("unsupported asset rights review field")
                result = repository.review_asset_rights_declaration(
                    account_id, asset_rights_review_match.group(1),
                    decision=payload.get("decision"), review_note=payload.get("reviewNote", ""))
            elif asset_moderation_route:
                if not account_id:
                    raise PermissionError("sign-in is required to review catalogue assets")
                payload = self._read_json(environ)
                if set(payload) - {"decision", "reviewNote"}:
                    raise ValueError("unsupported asset moderation field")
                result = repository.review_asset_moderation(
                    account_id, asset_moderation_match.group(1),
                    decision=payload.get("decision"), review_note=payload.get("reviewNote", ""))
            elif asset_status_route:
                if not account_id:
                    raise PermissionError("sign-in is required to read catalogue asset status")
                result = repository.get_catalogue_asset_status(
                    account_id, asset_status_match.group(1))
            elif asset_download_policy_route:
                if not account_id:
                    raise PermissionError("sign-in is required to manage download policy")
                if environ.get("QUERY_STRING"):
                    raise ValueError("download policy does not accept query parameters")
                from .asset_download_service import visual_download_policy
                result = visual_download_policy(connection, account_id,
                    asset_download_policy_match.group(1),
                    self._read_json(environ) if method == "PATCH" else None)
            elif asset_download_route:
                if not account_id:
                    raise PermissionError("sign-in is required to download an uploaded asset")
                query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                if query:
                    if query not in ({"published": ["1"]}, {"published": ["1"], "post": ["1"]}):
                        raise ValueError("invalid published download parameters")
                    from .asset_download_service import create_published_owner_download
                    result = create_published_owner_download(
                        connection, self.media_delivery, account_id,
                        asset_download_match.group(1), post=query.get("post") == ["1"])
                else:
                    if self.upload_storage is None:
                        raise UploadStorageUnavailable("no storage provider is configured")
                    from .asset_download_service import create_owner_download_url
                    result = create_owner_download_url(
                        connection, self.upload_storage, account_id,
                        asset_download_match.group(1), expires_in_seconds=300)
            elif asset_publish_route:
                if not account_id:
                    raise PermissionError("sign-in is required to publish catalogue assets")
                key = self._header(environ, "Idempotency-Key")
                if not key:
                    raise ValueError("Idempotency-Key is required")
                raw_length = environ.get("CONTENT_LENGTH") or "0"
                if not raw_length.isdigit() or int(raw_length) != 0:
                    raise ValueError("publish request body must be empty")
                result = repository.publish_catalogue_asset(
                    account_id, asset_publish_match.group(1), idempotency_key=key)
            elif is_upload_create_route or is_upload_finalize_route:
                if not account_id:
                    raise PermissionError("sign-in is required to upload content")
                if self.upload_storage is None:
                    raise UploadStorageUnavailable("no storage provider is configured")
                upload_coordinator = PostgresUploadCoordinator(
                    connection, self.upload_storage,
                    max_size_bytes=self.upload_max_size_bytes,
                )
                if is_upload_create_route:
                    payload = self._read_json(environ)
                    if set(payload) - {"displayName", "declaredMimeType", "sizeBytes", "visibility", "publishImmediately", "profileAvatar"}:
                        raise ValueError("unsupported upload session field")
                    profile_avatar = payload.get("profileAvatar", False)
                    if "profileAvatar" in payload and (profile_avatar is not True or payload.get("publishImmediately") is not True):
                        raise ValueError("profile photo requires direct publication")
                    if "publishImmediately" in payload:
                        if payload["publishImmediately"] is not True:
                            raise ValueError("publishImmediately must be true")
                        from .public_media_policy import MEDIA
                        from .direct_publication import direct_storage_ready
                        if (payload.get("visibility") != ("private" if profile_avatar else "public") or
                            payload.get("declaredMimeType") not in MEDIA or
                            type(payload.get("sizeBytes")) is not int or payload["sizeBytes"] < 1):
                            raise ValueError("unsupported media")
                        if profile_avatar and (payload["declaredMimeType"] != "image/jpeg" or
                                payload["sizeBytes"] > 45 * 1024):
                            raise ValueError("profile photo must be bounded JPEG")
                        direct_storage_ready(self.upload_storage)
                        if profile_avatar and not callable(getattr(self.upload_storage, "verify_profile_avatar", None)):
                            raise UploadStorageUnavailable("profile photo storage unavailable")
                    result = upload_coordinator.create_session(
                        account_id,
                        idempotency_key=self._header(environ, "Idempotency-Key"),
                        display_name=payload.get("displayName"),
                        declared_mime_type=payload.get("declaredMimeType"),
                        size_bytes=payload.get("sizeBytes"),
                        visibility=payload.get("visibility", "private"),
                    )
                    connection.commit()
                    if result.get("state") == "expired":
                        return self._response(
                            start_response, "410 Gone",
                            self._problem(request_id, 410, "upload_expired", "Upload session expired"),
                        )
                    status = "200 OK" if result.get("replayed") else "201 Created"
                    return self._response(start_response, status, result)
                payload = self._read_json(environ)
                immediate = None
                if set(payload) - {"videoMetadata", "customThumbnail", "automaticThumbnail", "postJob", "profileAvatar"} == {"sha256", "publishImmediately", "attested"}:
                    if payload["publishImmediately"] is not True or payload["attested"] is not True:
                        raise ValueError("public publication requires explicit attestation")
                    from .direct_publication import direct_storage_ready
                    immediate = direct_storage_ready(self.upload_storage)
                elif set(payload) != {"sha256"}:
                    raise ValueError("unsupported finalize fields")
                extra = {} if immediate is None else {
                    "immediate": immediate, "attestation": True, "repository": repository}
                if "profileAvatar" in payload:
                    if payload["profileAvatar"] is not True or immediate is None or set(payload) & {"postJob", "videoMetadata", "customThumbnail", "automaticThumbnail"}:
                        raise ValueError("invalid profile photo publication")
                    extra["profile_avatar"] = True
                if "postJob" in payload:
                    if not isinstance(payload["postJob"], str):
                        raise ValueError("invalid post job")
                    extra["post_job"] = payload["postJob"]
                if "videoMetadata" in payload:
                    from .direct_publication import video_metadata
                    extra["video_hints"] = video_metadata(payload["videoMetadata"])
                if "customThumbnail" in payload:
                    from .custom_video_thumbnail import normalize
                    extra["custom_thumbnail"] = normalize(payload["customThumbnail"], allow_square=True)
                if "automaticThumbnail" in payload:
                    if immediate is None or set(payload) & {"profileAvatar", "postJob", "customThumbnail"}:
                        raise ValueError("invalid automatic video thumbnail")
                    from .custom_video_thumbnail import normalize
                    # Optional decoder output from the selected local video. Bad
                    # or too-large derivative data must not block publication.
                    try:
                        extra["automatic_thumbnail"] = normalize(payload["automaticThumbnail"])
                    except ValueError:
                        pass
                result = upload_coordinator.finalize(
                    account_id,
                    upload_finalize_match.group(1),
                    idempotency_key=self._header(environ, "Idempotency-Key"),
                    sha256=payload.get("sha256"), **extra,
                )
                connection.commit()
                if result.get("state") == "expired":
                    return self._response(
                        start_response, "410 Gone",
                        self._problem(request_id, 410, "upload_expired", "Upload session expired"),
                    )
                status = ("200 OK" if result.get("publicationState") == "published" else
                          "200 OK" if immediate is not None and result.get("state") == "rejected" else
                          "202 Accepted" if result.get("state") == "verified" else "422 Unprocessable Entity")
                return self._response(start_response, status, result)
            elif path == "/feed/feedback":
                token = self._header(environ, "X-Feed-Session")
                if not token:
                    raise InvalidFeedSession("X-Feed-Session is required")
                query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                if set(query) != {"contentIds"} or len(query["contentIds"]) != 1:
                    raise ValueError("contentIds must be supplied once")
                content_ids = [value for value in query["contentIds"][0].split(",") if value]
                result = repository.get_feedback_state(
                    token, content_ids, expected_account_id=account_id
                )
            elif path == "/feed/events":
                token = self._header(environ, "X-Feed-Session")
                if not token:
                    raise InvalidFeedSession("X-Feed-Session is required")
                payload = self._read_json(environ)
                events = payload.get("events")
                if not isinstance(events, list):
                    raise ValueError("events must be an array")
                result = repository.ingest_events(
                    token, events, expected_account_id=account_id
                )
            elif path == "/social/posts":
                if not account_id:
                    raise PermissionError("sign-in is required to publish a post")
                payload = self._read_json(environ)
                if set(payload) - {"postType", "body", "attachmentContentId", "attachmentContentIds", "visibility"}:
                    raise ValueError("unsupported social post field")
                idempotency_key = self._header(environ, "Idempotency-Key")
                if not idempotency_key:
                    raise ValueError("Idempotency-Key is required")
                result = repository.create_social_post(
                    account_id,
                    idempotency_key=idempotency_key,
                    post_type=payload.get("postType"),
                    body=payload.get("body", ""),
                    attachment_content_id=payload.get("attachmentContentId"),
                    **({"attachment_content_ids": payload["attachmentContentIds"]} if "attachmentContentIds" in payload else {}),
                    visibility=payload.get("visibility"),
                )
            elif is_rights_route:
                if not account_id:
                    raise PermissionError("sign-in is required to submit a rights declaration")
                payload = self._read_json(environ)
                if set(payload) - {"rightsBasis", "rightsDetail", "statementVersion", "attested"}:
                    raise ValueError("unsupported rights declaration field")
                idempotency_key = self._header(environ, "Idempotency-Key")
                if not idempotency_key:
                    raise ValueError("Idempotency-Key is required")
                if payload.get("attested") is not True:
                    raise ValueError("explicit rights attestation is required")
                result = repository.submit_social_post_rights_declaration(
                    account_id,
                    rights_match.group(1),
                    idempotency_key=idempotency_key,
                    rights_basis=payload.get("rightsBasis"),
                    rights_detail=payload.get("rightsDetail", ""),
                    statement_version=payload.get("statementVersion", "2026-12-03"),
                    attested=payload.get("attested", False),
                )
            elif is_review_route:
                if not account_id:
                    raise PermissionError("sign-in is required to review a rights declaration")
                payload = self._read_json(environ)
                if set(payload) - {"decision", "reviewNote"}:
                    raise ValueError("unsupported rights review field")
                result = repository.review_social_post_rights_declaration(
                    account_id,
                    review_match.group(1),
                    decision=payload.get("decision"),
                    review_note=payload.get("reviewNote", ""),
                )
            else:
                if not account_id:
                    raise PermissionError("sign-in is required to review social content")
                payload = self._read_json(environ)
                if set(payload) - {"decision", "reviewNote"}:
                    raise ValueError("unsupported content review field")
                result = repository.review_social_post_moderation(
                    account_id,
                    content_review_match.group(1),
                    decision=payload.get("decision"),
                    review_note=payload.get("reviewNote", ""),
                )

            connection.commit()
            if path == "/topics" and topic_cache is not None:
                with trace_stage("public_topics.cache_write"):
                    topic_cache.write(result)
            if asset_rights_submit_route and result.get("replayed"):
                status = "200 OK"
            else:
                status = ("201 Created" if path == "/social/posts" or is_rights_route or asset_rights_submit_route else
                          "202 Accepted" if path == "/feed/events" else "200 OK")
            return self._response(start_response, status, result)
        except RefreshReplayDetected as exc:
            # Reuse detection revokes the entire refresh family; commit that
            # security action even though the request itself is rejected.
            if connection is not None:
                connection.commit()
            return self._response(start_response, "401 Unauthorized",
                                  self._problem(request_id, 401, "refresh_reuse_detected",
                                                "Refresh token rejected", str(exc)))
        except SignupProofRequired:
            self._rollback(connection)
            return self._response(start_response, "403 Forbidden",
                                  self._problem(request_id, 403, "email_proof_required" if self.email_signup_required else "phone_proof_required",
                                                "Verify your email first" if self.email_signup_required else "Verify your mobile number first"))
        except SignupRateLimited:
            self._rollback(connection)
            return self._response(start_response, "429 Too Many Requests",
                                  self._problem(request_id, 429, "email_rate_limited" if self.email_signup_required else "sms_rate_limited",
                                                "Verification delivery limit reached; try again later"))
        except EmailSignupConflict:
            self._rollback(connection)
            return self._response(start_response, "409 Conflict",
                                  self._problem(request_id, 409, "signup_unavailable", "Could not create another account; sign in or contact support"))
        except EmailUnavailable:
            self._rollback(connection)
            return self._response(start_response, "503 Service Unavailable",
                                  self._problem(request_id, 503, "email_unavailable", "Email verification unavailable", retryable=True))
        except PhoneSignupConflict:
            self._rollback(connection)
            return self._response(start_response, "409 Conflict",
                                  self._problem(request_id, 409, "signup_unavailable", "Cannot create another account with this number; sign in or contact support"))
        except SmsUnavailable:
            self._rollback(connection)
            return self._response(start_response, "503 Service Unavailable",
                                  self._problem(request_id, 503, "sms_unavailable", "SMS verification unavailable", retryable=True))
        except PasskeyConflict as exc:
            self._rollback(connection)
            return self._response(start_response, "409 Conflict",
                                  self._problem(request_id, 409, "credential_conflict",
                                                "Credential change blocked", str(exc)))
        except EnrollmentUnavailable:
            self._rollback(connection)
            return self._response(start_response,"503 Service Unavailable",
                                  self._problem(request_id,503,"authenticator_enrollment_unavailable",
                                                "Authenticator enrollment unavailable",retryable=True))
        except FactorRequired:
            self._rollback(connection)
            return self._response(start_response,"409 Conflict",
                                  self._problem(request_id,409,"authenticator_required",
                                                "Use an authenticator-compatible client and sign in again"))
        except FactorUnavailable:
            self._rollback(connection)
            return self._response(start_response,"503 Service Unavailable",
                                  self._problem(request_id,503,"authenticator_unavailable",
                                                "Authenticator verification unavailable",retryable=True))
        except InvalidCredentials as exc:
            # Failed password attempts write a coarse audit event. The auth
            # request has no other writes on this failure path.
            if connection is not None and (path == "/auth/username-sessions" or path.endswith("/verify")):
                connection.commit()
            else:
                self._rollback(connection)
            return self._response(start_response, "401 Unauthorized",
                                  self._problem(request_id, 401, "invalid_credentials",
                                                "Invalid credentials", str(exc)))
        except UsernameUnavailable as exc:
            self._rollback(connection)
            return self._response(start_response, "409 Conflict",
                                  self._problem(request_id, 409, "username_unavailable",
                                                "Username unavailable", str(exc)))
        except InvalidAuthInput as exc:
            self._rollback(connection)
            return self._response(start_response, "400 Bad Request",
                                  self._problem(request_id, 400, "invalid_auth_input",
                                                "Invalid authentication input", str(exc)))
        except PermissionError as exc:
            self._rollback(connection)
            return self._response(start_response, "401 Unauthorized",
                                  self._problem(request_id, 401, "unauthorized", "Unauthorized", str(exc)))
        except ModeratorAccessDenied as exc:
            self._rollback(connection)
            return self._response(start_response, "403 Forbidden",
                                  self._problem(request_id, 403, "forbidden",
                                                "Forbidden", str(exc)))
        except (IdempotencyConflict, UploadIdempotencyConflict) as exc:
            self._rollback(connection)
            return self._response(start_response, "409 Conflict",
                                  self._problem(request_id, 409, "idempotency_conflict",
                                                "Idempotency conflict", str(exc)))
        except UploadNotFound as exc:
            self._rollback(connection)
            return self._response(start_response, "404 Not Found",
                                  self._problem(request_id, 404, "upload_not_found", "Upload not found", str(exc)))
        except UploadTooLarge as exc:
            self._rollback(connection)
            return self._response(start_response, "413 Payload Too Large",
                                  self._problem(request_id, 413, "upload_too_large",
                                                "Upload too large", str(exc)))
        except UploadStorageUnavailable as exc:
            self._rollback(connection)
            return self._response(start_response, "503 Service Unavailable",
                                  self._problem(request_id, 503, "upload_storage_unavailable",
                                                "Upload storage unavailable", str(exc), retryable=True))
        except LiveNotFound as exc:
            self._rollback(connection)
            return self._response(start_response, "404 Not Found",
                self._problem(request_id, 404, "live_room_not_found", "Room not found"))
        except LiveConflict as exc:
            self._rollback(connection)
            return self._response(start_response, "409 Conflict",
                self._problem(request_id, 409, "live_room_conflict", "Room conflict", str(exc)))
        except InvalidFeedSession as exc:
            self._rollback(connection)
            return self._response(start_response, "401 Unauthorized",
                                  self._problem(request_id, 401, "invalid_feed_session", "Unauthorized", str(exc)))
        except InvalidFeedCursor as exc:
            self._rollback(connection)
            return self._response(start_response, "400 Bad Request",
                                  self._problem(request_id, 400, "invalid_cursor", "Invalid cursor", str(exc)))
        except OverflowError as exc:
            self._rollback(connection)
            return self._response(start_response, "413 Payload Too Large",
                                  self._problem(request_id, 413, "payload_too_large", "Payload Too Large", str(exc)))
        except (ValueError, TypeError) as exc:
            self._rollback(connection)
            return self._response(start_response, "400 Bad Request",
                                  self._problem(request_id, 400, "invalid_request", "Invalid request", str(exc)))
        except Exception as exc:
            # Correlate a failure using the generated request ID, not a raw
            # path or exception traceback that may contain credentials or PII.
            from .api_failure_log import log_failure
            log_failure(logging.getLogger(__name__), request_id, method, path, exc)
            self._rollback(connection)
            return self._response(start_response, "503 Service Unavailable",
                                  self._problem(request_id, 503, "feed_unavailable",
                                                "Feed service unavailable", retryable=True))
        finally:
            if connection is not None:
                try:
                    connection.rollback()
                except Exception:
                    pass
                try:
                    connection.close()
                except Exception:
                    pass


def create_feed_app(connection_factory, cursor_secret, authenticate_bearer, *,
                    upload_storage=None, upload_max_size_bytes=MAX_UPLOAD_FILE_BYTES,
                    media_delivery=None, auth_service=None, passkey_service=None,
                    recovery_service=None, verify_migration=None, creator_multipart_service=None,
                    creator_publication_service=None, phone_signup_required=False,
                    phone_signup_service=None, email_signup_required=False, email_signup_service=None, factor_login=None, factor_management=None,
                    public_topic_cache=None):
    """Return a WSGI app; mount it behind TLS, rate limits and request logging."""
    return FeedHttpApi(
        connection_factory, cursor_secret, authenticate_bearer,
        upload_storage=upload_storage,
        upload_max_size_bytes=upload_max_size_bytes,
        media_delivery=media_delivery,
        auth_service=auth_service,
        passkey_service=passkey_service,
        recovery_service=recovery_service, verify_migration=verify_migration,
        creator_multipart_service=creator_multipart_service,
        creator_publication_service=creator_publication_service,
        phone_signup_required=phone_signup_required,
        phone_signup_service=phone_signup_service,
        email_signup_required=email_signup_required,
        email_signup_service=email_signup_service,
        factor_login=factor_login,
        factor_management=factor_management,
        public_topic_cache=public_topic_cache,
    )
