"""Bounded, opt-in poster generation on successful authenticated preview demand.

Uses the existing immutable-source and quota ledger. No additional service or
source access: missing FFmpeg leaves the relay disabled rather than burning
generation attempts.
"""
import logging
import os
import shutil
import threading
import time
import tempfile
import uuid
from pathlib import Path

from .video_thumbnail import process_one

LOG = logging.getLogger(__name__)
# This relay shares a 512 MiB free API instance with interactive requests.
# Keep the dedicated worker's larger source limit independent.
RELAY_SOURCE_LIMIT = 16 * 1024**2
# Only a directly requested verified asset may use the larger disk/transfer
# budget. No bulk scan of larger uploads on the free API instance.
RELAY_REQUESTED_SOURCE_LIMIT = 96 * 1024**2
RELAY_REQUESTED_INTERVAL = 3600
RELAY_MEMORY_HEADROOM = 192 * 1024**2


def relay_capacity_available(source_limit=RELAY_SOURCE_LIMIT):
    """Fail closed if the container cannot establish a bounded memory budget."""
    pairs = (
        ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
        ("/sys/fs/cgroup/memory/memory.limit_in_bytes",
         "/sys/fs/cgroup/memory/memory.usage_in_bytes"),
    )
    for limit_path, usage_path in pairs:
        try:
            limit = int(Path(limit_path).read_text().strip())
            usage = int(Path(usage_path).read_text().strip())
            # Some cgroup v1 implementations report an effectively unlimited
            # integer. Such a value is not proof of a safe container budget.
            if not 0 < limit <= 1 << 40 or not 0 <= usage <= limit:
                continue
            return (limit - usage >= RELAY_MEMORY_HEADROOM and
                    shutil.disk_usage(tempfile.gettempdir()).free >= 2 * source_limit)
        except (OSError, ValueError):
            continue
    return False



class VideoThumbnailRelay:
    INTERVAL_SECONDS = 900
    RETRY_SECONDS = 300

    def __init__(self, connect, storage, *, env=None):
        self.connect = connect
        self.storage = storage
        self.env = os.environ if env is None else env
        self._lock = threading.Lock()
        self._running = False
        self._next = 0.0
        self._next_requested = 0.0

    def enabled(self):
        return (getattr(self.storage, "PROVIDER", None) == "neon_object_storage"
                and self.env.get("MOBSTER_ENABLE_VIDEO_THUMBNAIL_RELAY", "false").lower() == "true"
                and shutil.which("ffmpeg") is not None)

    def wake(self, asset=None):
        if not self.enabled():
            return
        with self._lock:
            now = time.monotonic()
            if self._running or now < self._next:
                return
            requested = asset if asset and now >= self._next_requested else None
            self._running = True
            try:
                threading.Thread(target=self._drain, name="mobster-video-thumbnail",
                                 args=(requested,) if requested else (), daemon=True).start()
            except Exception:
                self._running = False
                self._next = now + self.RETRY_SECONDS

    def _drain(self, requested=None):
        failed = True
        try:
            if not self.enabled() or not relay_capacity_available():
                LOG.info("Video poster maintenance deferred: runtime or resource headroom unavailable")
                return
            with self.connect() as connection:
                processed = False
                if requested and relay_capacity_available(RELAY_REQUESTED_SOURCE_LIMIT):
                    # Only the current owner's immutable asset can use this
                    # path. Non-owner previews never enlarge the transfer cap.
                    processed = process_one(connection, self.storage,
                        source_limit=RELAY_REQUESTED_SOURCE_LIMIT,
                        preferred_asset=requested[0], preferred_owner=requested[1])
                    if processed:
                        self._next_requested = time.monotonic() + RELAY_REQUESTED_INTERVAL
                if not processed:
                    processed = process_one(connection, self.storage,
                                            source_limit=RELAY_SOURCE_LIMIT)
            failed = False
            LOG.info("Video poster maintenance processed=%s", processed)
        except Exception as error:
            LOG.warning("Video poster maintenance failed (%s)", type(error).__name__)
        finally:
            with self._lock:
                self._running = False
                self._next = time.monotonic() + (self.RETRY_SECONDS if failed else self.INTERVAL_SECONDS)

    def wrap(self, application):
        def handler(environ, start_response):
            path = environ.get("PATH_INFO", "")
            auth = environ.get("HTTP_AUTHORIZATION", "")
            eligible = (self.enabled() and environ.get("REQUEST_METHOD") == "POST"
                        and auth.startswith("Bearer ") and bool(auth[7:].strip())
                        and path.startswith(("/v1/community/media/", "/v1/community/assets/"))
                        and environ.get("QUERY_STRING") == "thumbnail=1")
            if not eligible:
                return application(environ, start_response)
            successful = False

            def tracked(status, headers, exc_info=None):
                nonlocal successful
                successful = status.startswith("2")
                return start_response(status, headers, exc_info)

            response = application(environ, tracked)

            def after_response():
                completed = False
                try:
                    yield from response
                    completed = True
                finally:
                    close = getattr(response, "close", None)
                    if callable(close):
                        close()
                    if completed and successful:
                        requested = None
                        # Only the authenticated API may set the internal hint;
                        # the raw path and Authorization header alone do not.
                        hint = environ.get("mobster.requested_video_poster")
                        if path.startswith("/v1/community/assets/") and isinstance(hint, tuple) and len(hint) == 2:
                            try:
                                asset, owner = (str(uuid.UUID(str(part))) for part in hint)
                                if asset == str(uuid.UUID(path.rsplit("/",1)[-1])):
                                    requested = (asset, owner)
                            except ValueError:
                                pass
                        if requested:
                            self.wake(requested)
                        else:
                            self.wake()

            return after_response()

        return handler
