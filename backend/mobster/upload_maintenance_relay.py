"""Bounded upload lifecycle maintenance on real authenticated WSGI demand.

This is not an antivirus worker. The dedicated scanner/metadata pipeline retains
its own evidence and dependency gates; no pending scan is marked complete here.
"""
from __future__ import annotations

import logging
import os
import threading
import time

from .storage_lifecycle import run_staging_maintenance

LOG = logging.getLogger(__name__)


class UploadMaintenanceRelay:
    INTERVAL_SECONDS = 3600
    RETRY_SECONDS = 300
    BATCH_LIMIT = 2

    def __init__(self, connect, storage, *, env=None):
        self.connect = connect
        self.storage = storage
        self.env = os.environ if env is None else env
        self._lock = threading.Lock()
        self._running = False
        self._next = 0.0

    def enabled(self):
        return (self.storage is not None
                and self.env.get("MOBSTER_ENABLE_STAGING_CLEANUP", "false").lower() == "true")

    def wake(self):
        if not self.enabled():
            return
        with self._lock:
            now = time.monotonic()
            if self._running or now < self._next:
                return
            self._running = True
            try:
                threading.Thread(target=self._drain, name="mobster-upload-maintenance",
                                 daemon=True).start()
            except Exception:
                self._next = now + self.RETRY_SECONDS
                self._running = False
                LOG.warning("Upload maintenance could not start")

    def _drain(self):
        failed = True
        try:
            if not self.enabled():
                return
            with self.connect() as connection:
                result = run_staging_maintenance(connection, self.storage,
                                                 limit=self.BATCH_LIMIT)
            # Warning-level one-line operational audit is visible even in a
            # default Gunicorn configuration. No upload IDs, URLs or user data.
            failed = bool(result["errors"])
            LOG.warning("Upload maintenance pass: expired=%s post_cleaned=%s abandoned_cleaned=%s skipped=%s errors=%s",
                        result["expired"], result["post_cleaned"], result["cleaned"],
                        result["skipped"], ",".join(result["errors"]) or "none")
        except Exception as error:
            LOG.warning("Upload maintenance failed (%s); reservations retained for retry",
                        type(error).__name__)
        finally:
            with self._lock:
                self._next = time.monotonic() + (self.RETRY_SECONDS if failed else self.INTERVAL_SECONDS)
                self._running = False

    def wrap(self, application):
        def handler(environ, start_response):
            # Only genuine successful authenticated account/upload calls.
            # Do not trigger from health checks, guest traffic, or forged tokens.
            path = environ.get("PATH_INFO", "")
            auth = environ.get("HTTP_AUTHORIZATION", "")
            eligible = (self.enabled() and auth.startswith("Bearer ") and bool(auth[7:].strip())
                        and (path.startswith("/v1/me/") or path == "/v1/uploads"
                             or path.startswith("/v1/uploads/") or path == "/v1/social/posts"))
            if not eligible:
                return application(environ, start_response)
            successful = False

            def tracked(status, headers, exc_info=None):
                nonlocal successful
                successful = status.startswith("2")
                return start_response(status, headers, exc_info)

            response = application(environ, tracked)

            # Only run after the response is fully consumed and any API
            # transaction and iterator have finished. Aborted/failed requests
            # never start maintenance. Scope stays local to a real API demand.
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
