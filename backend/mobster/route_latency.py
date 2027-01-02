"""Opt-in, process-local aggregate response-header latency; no request identifiers."""
from __future__ import annotations

import json
import logging
import math
import threading
import time
from bisect import bisect_left

# Exact, static paths only. Do not add a dynamic ID, query or media route.
ROUTES = frozenset({
    "/v1/feed", "/v1/search", "/v1/topics", "/v1/community/posts", "/v1/community/comments",
    "/v1/community/likes", "/v1/me/follow", "/v1/me/follow-requests",
    "/v1/me/profile", "/v1/me/library/saved", "/v1/me/library/liked",
    "/v1/me/library/disliked", "/v1/me/library/history", "/v1/me/library/state",
})
METHODS = frozenset({"GET", "POST", "PATCH", "DELETE", "HEAD", "PUT", "OPTIONS"})
BOUNDS_MS = (10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000, 30000, 60000)
WINDOW_SECONDS = 60


class RouteLatency:
    """Fixed route/method/status cardinality; histogram windows are mergeable."""

    def __init__(self, clock=time.monotonic, logger=None):
        self.clock = clock
        self.logger = logger if logger is not None else logging.getLogger("gunicorn.error")
        self._lock = threading.Lock()
        self._since = None
        self._histograms = {}

    def record(self, route, method, status, started):
        if route not in ROUTES:
            return
        method = method if method in METHODS else "OTHER"
        family = status[0] + "xx" if isinstance(status, str) and len(status) >= 3 and status[:3].isascii() and status[:3].isdigit() and status[0] in "12345" else "other"
        now = self.clock()
        elapsed = (now - started) * 1000
        if not math.isfinite(elapsed) or elapsed < 0:
            return
        report = None
        with self._lock:
            # A thread may acquire the lock after a later observation; never
            # rotate backwards. Attribute it to the current reporting window.
            if self._since is None:
                self._since = now
            elif now - self._since >= WINDOW_SECONDS:
                report = self._histograms
                self._histograms = {}
                self._since = now
            key = (route, method, family)
            bins = self._histograms.setdefault(key, [0] * (len(BOUNDS_MS) + 1))
            bins[bisect_left(BOUNDS_MS, elapsed)] += 1
        if report:
            for (route, method, family), bins in sorted(report.items()):
                count = sum(bins)
                rank = (95 * count + 99) // 100
                cumulative = 0
                p95 = None
                for i, n in enumerate(bins):
                    cumulative += n
                    if cumulative >= rank:
                        p95 = BOUNDS_MS[i] if i < len(BOUNDS_MS) else None
                        break
                # Null upper bound means overflow, not zero or missing samples.
                self.logger.info("mobster_route_header_latency %s", json.dumps({
                    "route": route, "method": method, "status_family": family,
                    "bounds_ms": BOUNDS_MS, "histogram": bins, "count": count,
                    "p95_upper_ms": p95,
                }, separators=(",", ":")))


class RouteLatencyMiddleware:
    """Measure once after first successful start_response, including lazy WSGI."""

    def __init__(self, application, metrics=None):
        self.application = application
        self.metrics = metrics if metrics is not None else RouteLatency()

    def __call__(self, environ, start_response):
        route = environ.get("PATH_INFO", "")
        if route not in ROUTES:
            return self.application(environ, start_response)
        method = environ.get("REQUEST_METHOD", "")
        try:
            started = self.metrics.clock()
        except Exception:
            return self.application(environ, start_response)
        recorded = False

        def observed(status, headers, exc_info=None):
            nonlocal recorded
            result = start_response(status, headers, exc_info) if exc_info is not None else start_response(status, headers)
            if not recorded:
                recorded = True
                try:
                    self.metrics.record(route, method, status, started)
                except Exception:
                    # Observability must not change any application response.
                    pass
            return result

        return self.application(environ, observed)
