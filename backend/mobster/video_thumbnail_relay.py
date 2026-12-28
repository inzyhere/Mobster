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

from .video_thumbnail import process_one, DEFAULT_SOURCE_LIMIT

LOG = logging.getLogger(__name__)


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

    def enabled(self):
        return (getattr(self.storage, "PROVIDER", None) == "neon_object_storage"
                and self.env.get("MOBSTER_ENABLE_VIDEO_THUMBNAIL_RELAY", "false").lower() == "true"
                and shutil.which("ffmpeg") is not None)

    def wake(self):
        if not self.enabled():
            return
        with self._lock:
            now = time.monotonic()
            if self._running or now < self._next:
                return
            self._running = True
            try:
                threading.Thread(target=self._drain, name="mobster-video-thumbnail",
                                 daemon=True).start()
            except Exception:
                self._running = False
                self._next = now + self.RETRY_SECONDS

    def _drain(self):
        failed = True
        try:
            if not self.enabled():
                return
            with self.connect() as connection:
                processed = process_one(connection, self.storage,
                                        source_limit=DEFAULT_SOURCE_LIMIT)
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
                        self.wake()

            return after_response()

        return handler
