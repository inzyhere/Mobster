"""Small allowlisted diagnostic event for unexpected API failures."""
from __future__ import annotations

import json
import re
import uuid

from .db_pool import DatabasePoolUnavailable
from .route_latency import METHODS, ROUTES

# Labels are constants, not excerpts of a request path.
_STATIC = frozenset(route[3:] for route in ROUTES) | {
    "/topics", "/feed/events", "/feed/feedback", "/social/posts", "/uploads",
    "/me/events", "/me/posts", "/me/account-profile", "/me/blocked",
    "/community/shares", "/community/accounts/search",
}
_PROFILE = re.compile(r"/community/profiles/[0-9a-fA-F-]{36}(?:/(?:followers|following|posts|assets|media))?")


def failure_event(request_id, method, path, error):
    """Return only a generated correlation ID, fixed labels and category.

    Never serialize exception messages, SQL parameters, tracebacks, headers,
    raw identifiers in paths, or URL queries.
    """
    try:
        identifier = str(uuid.UUID(request_id, version=None))
        if uuid.UUID(identifier).version != 4:
            identifier = None
    except (ValueError, AttributeError, TypeError):
        identifier = None
    if path in _STATIC:
        route = path
    elif _PROFILE.fullmatch(path):
        route = "/community/profiles/:id"
    else:
        route = "other"
    if isinstance(error, DatabasePoolUnavailable):
        category = "database_checkout"
    elif isinstance(error, TimeoutError):
        category = "timeout"
    elif type(error).__module__.split(".", 1)[0] == "psycopg":
        category = "database"
    elif isinstance(error, OSError):
        category = "io"
    else:
        category = "unexpected"
    return {
        "event": "api_unhandled",
        "request_id": identifier,
        "method": method if method in METHODS else "OTHER",
        "route": route,
        "category": category,
    }


def log_failure(logger, request_id, method, path, error):
    try:
        logger.error("mobster_api_failure %s", json.dumps(
            failure_event(request_id, method, path, error), separators=(",", ":")))
    except Exception:
        # Even a broken diagnostic handler must not replace the API's error
        # response or prevent database cleanup.
        pass
