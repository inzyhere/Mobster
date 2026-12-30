"""Database-backed rate limiting for sensitive Mobster API operations."""
from __future__ import annotations

import hmac
import logging
import time
from threading import Lock
from urllib.parse import parse_qs

from .db_pool import DatabasePoolUnavailable
from .provider_gateway import OPENVERSE_PATHS
from .provider_batch import BATCH_PATH, QUOTA_KEY


class DatabaseRateLimitMiddleware:
    """Shared fixed-window limits for sensitive writes and authentication routes.

    The bucket identity is a domain-separated HMAC keyed by the server secret; raw client addresses are not persisted.
    If migration 013 has not yet been applied or PostgreSQL is unavailable, this
    middleware fails open and logs once so an incomplete rollout cannot take the
    entire API offline. Explicit bounded-pool exhaustion instead fails closed.
    Apply migration 013 before enabling this protection.
    """

    def __init__(self, application, connection_factory, identity_secret):
        if not isinstance(identity_secret, bytes) or len(identity_secret) < 32:
            raise ValueError("identity_secret must contain at least 32 random bytes")
        self.application = application
        self.connection_factory = connection_factory
        self.identity_secret = identity_secret
        self._warned_unavailable = False
        self._cleanup_lock = Lock()
        self._next_cleanup = time.monotonic() + 120


    @staticmethod
    def _privileged_path(path):
        # PATH_INFO is normalized by the outer /v1 prefix middleware.
        # Match complete namespaces, not user-controlled object IDs.
        return path in {"/moderation", "/admin", "/staff"} or path.startswith(
            ("/moderation/", "/admin/", "/staff/")
        )

    @staticmethod
    def _identity_path(path):
        return (path == "/auth" or path.startswith("/auth/")
                or path == "/me/credentials" or path.startswith("/me/passkeys/")
                or path == "/me/factors" or path.startswith("/me/factors/")
                or path == "/me/security" or path.startswith("/me/security/"))

    @staticmethod
    def _policy(path, method):
        if path.startswith("/me/status-updates/") and method=="GET":
            return ("status-push-read",30,60)
        if path.startswith("/me/rights/") and method in {"GET","POST"}:
            return ("rights-claim-read" if method=="GET" else "rights-claim-write",15 if method=="GET" else 5,60)
        if path.startswith("/me/moderation/notices") and method in {"GET","POST"}:
            return ("moderation-notice-read" if method=="GET" else "moderation-appeal-write",30 if method=="GET" else 10,60)
        if path == "/me/events" and method == "GET":
            return ("realtime-replay",60,60)
        if path.startswith("/media/hls/") and method in {"GET", "HEAD"}:
            return ("hls-playback", 120, 60)
        if path.startswith("/media/terabox/") and method in {"GET", "HEAD"}:
            return ("creator-playback", 120, 60)
        if path == "/storage/cloudflare/callback" and method == "GET":
            return ("creator-consent-callback", 20, 60)
        if path in {"/me/storage/connections", "/me/uploads/policy"} and method == "GET":
            return ("creator-storage-read", 30, 60)
        if path.startswith("/me/storage/") and method in {"GET", "POST"}:
            if path.endswith("/publish") and method == "POST":
                return ("creator-publication", 6, 60)
            if path.endswith(("/part", "/chunk")) and method == "POST":
                return ("creator-upload-part", 120, 60)
            return ("creator-storage-control", 30, 60)
        if path in {"/moderation/live-chat","/moderation/live-chat-reports"} and method in {"GET","POST"}:
            return ("native-live-chat-review-read" if method == "GET" else "native-live-chat-review-write", 30, 60)
        if path.startswith("/live/external/") and "/pulse/" in path and method=="POST":
            return ("external-pulse-read" if path.endswith("/snapshot") else "external-pulse-write",
                    60 if path.endswith("/snapshot") else 30,60)
        if path.startswith("/live/rooms/") and "/pulse" in path and method in {"GET","POST"}:
            return ("native-pulse-read" if method == "GET" else "native-pulse-write", 60 if method == "GET" else 30, 60)
        if path.startswith("/live/rooms/") and "/chat" in path and method in {"GET","POST"}:
            return ("native-live-chat-read" if method == "GET" else "native-live-chat-write", 30 if method == "GET" else 20, 60)
        if path == "/live/rooms" and method == "GET":
            return ("native-live-dashboard", 30, 60)
        if path.startswith("/live/") and method == "POST":
            if path.startswith("/live/control/"):
                if path.endswith("/authorize/publish"):
                    return ("native-live-edge-publish", 60, 60)
                if path.endswith("/authorize/view"):
                    return ("native-live-edge-view", 240, 60)
                if path.endswith("/authorize"):
                    # Legacy clients keep their own budget during rollout.
                    return ("native-live-edge", 240, 60)
            if "/grants/" in path:
                return ("native-live-grants", 30, 60)
            if path.startswith("/live/control/"):
                return ("native-live-ingest", 120, 60)
            return ("native-live-owner-control", 20, 60)
        if path == "/search/history" and method in {"GET","POST"}:
            return ("search-history", 30, 60)
        if path == "/community/comment-gifs/recent" and method == "GET":
            return ("comment-gif-recent", 30, 60)
        if path == "/community/comment-gifs/search" and method == "GET":
            return ("comment-gif-search", 12, 60)
        if path == "/community/comment-gifs/item" and method == "GET":
            return ("comment-gif-item", 30, 60)
        if path == "/search" and method == "GET":
            return ("search", 30, 60)
        if path == BATCH_PATH and method == "POST":
            return ("provider-batch", 6, 60)
        if path == "/feed/providers/peertube" and method == "GET":
            return ("video-provider", 6, 60)
        if path in OPENVERSE_PATHS and method == "GET":
            return ("music-open", 6, 60)
        if method == "GET" and path.startswith("/music/tracks/") and path.endswith("/download"):
            return ("music-download", 15, 60)
        if method == "GET" and (path.startswith("/music/") or path.startswith("/feed/music/")):
            return ("music-read", 90, 60)
        if method == "POST" and path.startswith("/music/tracks/") and path.endswith("/download-policy"):
            return ("music-download-policy", 15, 60)
        if path == "/music/playlists" and method == "POST":
            return ("music-write", 30, 60)
        if method != "OPTIONS" and DatabaseRateLimitMiddleware._privileged_path(path):
            if path == "/admin/auth/challenge":
                return ("operator-challenge", 60, 60)
            if path.startswith(("/admin/auth/", "/staff/auth/")):
                return ("operator-auth", 10, 60)
            if path.startswith("/moderation/preview/"):
                return ("moderation-preview", 30, 60)
            if path.startswith("/moderation/comment-media/"):
                return ("moderation-evidence", 30, 60)
            return ("privileged-read" if method in {"GET", "HEAD"} else "privileged-write", 30, 60)
        if method != "OPTIONS" and DatabaseRateLimitMiddleware._identity_path(path):
            if path.startswith(("/auth/factors/", "/auth/totp/", "/me/factors/", "/me/security/totp")) or path == "/me/factors":
                return ("auth-factor", 10, 60)
            if path.startswith("/me/passkeys/") or path == "/me/credentials":
                return ("account-security", 20, 60)
            if method != "POST":
                return ("auth", 20, 60)
        if method != "POST":
            return None
        if path == "/auth/signup/email/send":
            return ("signup-email-send", 5, 60)
        if path == "/auth/signup/email/verify":
            return ("signup-email-verify", 15, 60)
        if path == "/auth/signup/phone/send":
            return ("signup-sms-send", 5, 60)
        if path == "/auth/signup/phone/verify":
            return ("signup-sms-verify", 15, 60)
        if path in {"/auth/accounts", "/auth/username-sessions",
                    "/auth/refresh", "/auth/logout", "/auth/password", "/auth/confirm", "/auth/usernames/availability",
                    "/auth/recovery-contacts", "/auth/recovery-links/consume"}:
            return ("auth", 20, 60)
        if path.startswith("/auth/passkeys/"):
            return ("passkey", 20, 60)
        if DatabaseRateLimitMiddleware._identity_path(path):
            return ("auth", 20, 60)
        if path == "/community/reports":
            return ("content-report", 10, 60)
        if path in {"/me/posts/withdraw", "/me/posts/edit", "/me/content/delete"}:
            return ("content-management", 30, 60)
        if path in {"/me/avatar", "/me/avatar/draft"}:
            return ("profile-avatar", 10, 60)
        if path.startswith(("/community/media/", "/community/assets/")):
            return ("community-media", 60, 60)
        if path == "/community/discussions/resolve":
            return ("discussion-resolve", 30, 60)
        if path == "/community/comment-media":
            return ("comment-media-upload", 10, 60)
        if path.startswith("/community/comment-media/"):
            return ("community-media", 60, 60)
        if path == "/community/comments":
            return ("comment-write", 30, 60)
        if path == "/community/shares":
            return ("community-share", 10, 60)
        if path == "/community/likes":
            return ("community-like", 60, 60)
        if path == "/community/accounts/search":
            return ("account-search", 30, 60)
        if path in {"/me/follow", "/me/block"}:
            return ("relationship-write", 30, 60)
        if path in {"/me/notifications", "/me/notifications/preferences"}:
            return ("notification-write", 60, 60)
        if path == "/me/engagement":
            return ("engagement-sync", 30, 60)
        if path == "/me/library/state":
            return ("library-read", 120, 60)
        if path in {"/me/library/saved", "/me/library/liked", "/me/library/disliked", "/me/library/history"}:
            return ("library-write", 120, 60)
        if path in {"/social/posts", "/uploads", "/feed/events"}:
            return ("write:" + path, 120 if path == "/feed/events" else 30, 60)
        if path.endswith("/rights-declarations") or path.endswith("/finalize"):
            return ("asset-write", 30, 60)
        return None

    @staticmethod
    def _client_address(environ):
        # Render's edge proxy appends the address it observed to X-Forwarded-For.
        # Use the final hop, not the first user-supplied value.
        forwarded = environ.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            candidate = forwarded.split(",")[-1].strip()
            if candidate and len(candidate) <= 64:
                return candidate
        remote = environ.get("REMOTE_ADDR", "").strip()
        return remote[:64] if remote else "unknown"

    def _bucket_key(self, scope, identity):
        message = b"fluxhub-rate-limit-v1\0" + (scope + "\0" + identity).encode("utf-8")
        return hmac.new(self.identity_secret, message, "sha256").hexdigest()

    def _cleanup_due(self):
        # Process-local throttle; wall-clock changes do not amplify cleanup.
        with self._cleanup_lock:
            now = time.monotonic()
            if now < self._next_cleanup:
                return False
            self._next_cleanup = now + 120
            return True

    @staticmethod
    def _cleanup_expired(connection, cursor):
        # Maintenance is optional and must not roll back a committed decision
        # or turn a protected-route admission into a fail-open attempt. A
        # savepoint isolates timeouts and missing privileges.
        try:
            with connection.transaction():
                cursor.execute("SELECT pg_try_advisory_xact_lock(%s,%s)", (1836281716, 13))
                if cursor.fetchone() != (True,):
                    return
                cursor.execute("SELECT current_setting('statement_timeout')")
                previous = cursor.fetchone()[0]
                cursor.execute("SET LOCAL statement_timeout='100ms'")
                cursor.execute(
                    """WITH expired AS (
                           SELECT bucket_key, window_start
                           FROM api_rate_limit_bucket
                           WHERE updated_at < statement_timestamp() - interval '2 days'
                           ORDER BY updated_at, bucket_key, window_start
                           LIMIT 256 FOR UPDATE SKIP LOCKED
                       )
                       DELETE FROM api_rate_limit_bucket b USING expired e
                       WHERE b.bucket_key=e.bucket_key AND b.window_start=e.window_start"""
                )
                cursor.execute("SELECT set_config('statement_timeout',%s,true)", (previous,))
        except Exception:
            logging.getLogger(__name__).debug("Rate-limit cleanup deferred")

    def _consume_many(self, buckets):
        """Charge ordered buckets in one short transaction, stopping at denial.

        The per-client bucket is first, followed by global minute and day
        buckets. This ordering is shared by direct and batched provider routes.
        A denial commits the charged prefix. Saturated counters stop at the limit; a denied request never increments or extends the saturated row.
        A database failure rolls back the entire reservation.
        """
        now = int(time.time())
        connection = self.connection_factory()
        try:
            allowed, retry_after = True, 0
            with connection.cursor() as cursor:
                for key, limit, window_seconds in buckets:
                    if type(limit) is not int or not 1<=limit<=2**31-1 or type(window_seconds) is not int or window_seconds<1:
                        raise ValueError("invalid rate-limit policy")
                    window_start = now - (now % window_seconds)
                    cursor.execute(
                        """
                        INSERT INTO api_rate_limit_bucket
                            (bucket_key, window_start, request_count, updated_at)
                        VALUES (%s, %s, 1, now())
                        ON CONFLICT (bucket_key, window_start)
                        DO UPDATE SET
                            request_count = api_rate_limit_bucket.request_count + 1,
                            updated_at = now()
                        WHERE api_rate_limit_bucket.request_count < %s
                        RETURNING request_count
                        """,
                        (key, window_start, limit),
                    )
                    row = cursor.fetchone()
                    allowed = row is not None and int(row[0]) <= limit
                    retry_after = max(1, window_seconds - (now - window_start))
                    if not allowed:
                        break
                # Only one bounded maintenance attempt every two minutes
                # per worker; simultaneous workers never wait on the lock.
                if self._cleanup_due():
                    self._cleanup_expired(connection, cursor)
            connection.commit()
            return allowed, retry_after
        except Exception:
            connection.rollback()
            raise
        finally:
            try:
                connection.close()
            except Exception:
                pass

    def _provider_buckets(self, provider, identity):
        # Exactly the existing individual-route namespaces and budgets.
        if provider == "native_music":
            return [(self._bucket_key("music-read", identity), 90, 60)]
        if provider == "peertube":
            scope, minute, day = "video-provider", 6, 120
        elif provider == "openverse":
            scope, minute, day = "music-open", 3, 60
        else:
            raise ValueError("unsupported provider quota")
        return [
            (self._bucket_key(scope, identity), 6, 60),
            (self._bucket_key(scope + "-global-minute", "all"), minute, 60),
            (self._bucket_key(scope + "-global-day", "all"), day, 86400),
        ]

    def _reserve_batch_provider(self, provider, identity):
        # Each requested lane consumes its own reservation, including two
        # different PeerTube surfaces. No connection survives network I/O.
        allowed, retry_after = self._consume_many(self._provider_buckets(provider, identity))
        return allowed, 0 if allowed and provider != "native_music" else retry_after

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "")
        method = environ.get("REQUEST_METHOD", "GET").upper()
        policy = self._policy(path, method)
        hls_playback = path.startswith("/media/hls/")
        comment_storage = path == "/community/comment-media" and method == "POST"
        # Optional server provider calls must never bypass their existing
        # admission budget on a limiter outage. KLIPY's separate direct
        # client configuration endpoint is not a provider proxy.
        comment_gif_provider = method == "GET" and path in {
            "/community/comment-gifs/search", "/community/comment-gifs/item",
        }
        creator_storage = (path.startswith(("/me/storage/", "/media/terabox/")) or
            path in {"/me/uploads/policy", "/storage/cloudflare/callback"})
        music_feed = path == "/feed" and method == "GET" and "music" in parse_qs(
            environ.get("QUERY_STRING", "")).get("surface", [])
        if music_feed:
            policy = ("music-read", 90, 60)
        protected_music = music_feed or path in OPENVERSE_PATHS or path.startswith(("/music/", "/feed/music/"))
        live_feed = path == "/feed" and method == "GET" and "live" in parse_qs(
            environ.get("QUERY_STRING", "")).get("surface", [])
        if live_feed:
            policy = ("native-live-read", 30, 60)
        live_control = (path in {"/moderation/live-chat","/moderation/live-chat-reports"} or
            (path.startswith("/live/") and (method == "POST" or (method == "GET" and (path == "/live/rooms" or "/chat" in path or "/pulse" in path)))))
        privileged = self._privileged_path(path)
        identity_control = self._identity_path(path) or path.startswith(("/me/moderation/notices","/me/rights/","/me/status-updates/"))
        if policy is not None:
            scope, limit, window_seconds = policy
            identity = self._client_address(environ)
            key = self._bucket_key(scope, identity)
            try:
                buckets = [(key, limit, window_seconds)]
                if path == "/feed/providers/peertube":
                    buckets = self._provider_buckets("peertube", identity)
                elif path in OPENVERSE_PATHS:
                    buckets = self._provider_buckets("openverse", identity)
                else:
                    if path == "/admin" or path.startswith("/admin/"):
                        buckets.append((self._bucket_key(scope + "-global", "all"), min(120, limit * 3), 60))
                        buckets.append((self._bucket_key("operator-global-day", "all"), 6000, 86400))
                    if path.startswith("/me/status-updates/"):
                        buckets.append((self._bucket_key("status-push-read-global","all"),120,60))
                    if path.startswith("/me/rights/"):
                        buckets.append((self._bucket_key(scope+"-global","all"),60 if method=="GET" else 15,60))
                    if path == "/me/events":
                        buckets.append((self._bucket_key("realtime-replay-global", "all"), 600, 60))
                    if hls_playback:
                        buckets.append((self._bucket_key("hls-playback-global", "all"), 1200, 60))
                    if comment_storage:
                        buckets.append((self._bucket_key("comment-media-upload-global", "all"), 30, 60))
                    if path in {"/search", "/search/history"}:
                        buckets.append((self._bucket_key("search-global", "all"), 120, 60))
                    if path.startswith("/me/storage/uploads/") and path.endswith("/publish") and method == "POST":
                        buckets.append((self._bucket_key("creator-publication-global", "all"), 6, 60))
                allowed, retry_after = self._consume_many(buckets)
                if not allowed:
                    body = (
                        '{"type":"about:blank","title":"Too Many Requests",'
                        '"status":429,"code":"rate_limited",'
                        '"detail":"Please wait before retrying this request."}'
                    ).encode("utf-8")
                    start_response("429 Too Many Requests", [
                        ("Content-Type", "application/problem+json; charset=utf-8"),
                        ("Content-Length", str(len(body))),
                        ("Cache-Control", "no-store"),
                        ("Retry-After", str(retry_after)),
                    ])
                    return [body]
                if path == BATCH_PATH:
                    # Trusted WSGI environment callback, never an HTTP header.
                    environ[QUOTA_KEY] = lambda provider: self._reserve_batch_provider(provider, identity)
            except DatabasePoolUnavailable:
                # A full pool is deliberate backpressure, not permission to
                # run an unmetered request or create another connection.
                body = b'{"code":"database_unavailable","status":503}'
                start_response("503 Service Unavailable", [
                    ("Content-Type", "application/problem+json"),
                    ("Cache-Control", "no-store"),
                    ("Content-Length", str(len(body))),
                    ("Retry-After", "2"),
                ])
                return [body]
            except Exception:
                if not self._warned_unavailable:
                    # Fixed diagnostic only. Driver exception text can contain
                    # connection details; never put it in request logs.
                    logging.getLogger(__name__).warning(
                        "API rate limiting unavailable; verify migration 013 and database connectivity"
                    )
                    self._warned_unavailable = True
                if privileged or identity_control or path in {"/search","/search/history","/me/events"} or protected_music or live_feed or live_control or creator_storage or comment_storage or comment_gif_provider or hls_playback or path in {"/feed/providers/peertube", BATCH_PATH}:
                    body = (b'{"code":"search_unavailable","status":503}' if path == "/search"
                            else b'{"code":"provider_batch_unavailable","status":503}' if path == BATCH_PATH
                            else b'{"code":"video_provider_unavailable","status":503}' if path == "/feed/providers/peertube"
                            else b'{"code":"native_live_unavailable","status":503}' if live_feed or live_control
                            else b'{"code":"music_unavailable","status":503}' if protected_music
                            else b'{"code":"hls_unavailable","status":503}' if hls_playback
                            else b'{"code":"comment_storage_unavailable","status":503}' if comment_storage
                            else b'{"code":"comment_gif_unavailable","status":503}' if comment_gif_provider
                            else b'{"code":"creator_storage_unavailable","status":503}' if creator_storage
                            else b'{"code":"privileged_unavailable","status":503}' if privileged
                            else b'{"code":"identity_unavailable","status":503}')
                    start_response("503 Service Unavailable", [("Content-Type", "application/problem+json"),
                                   ("Cache-Control", "no-store"), ("Content-Length", str(len(body))),
                                   ("Retry-After", "2")])
                    return [body]
        return self.application(environ, start_response)

