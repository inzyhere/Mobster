"""Explicit read-only serving lane; primary retains all discovery and mutations."""
import json

READ_ROUTES = frozenset({
    "/v1/topics", "/v1/me/profile", "/v1/me/follow-requests",
    "/v1/me/library/saved", "/v1/me/library/liked", "/v1/me/library/disliked",
    "/v1/me/library/history", "/v1/me/library/state",
})
PROBES = frozenset({"/health", "/ready"})


def replica_mode(environ):
    def on(name):
        return environ.get(name, "").strip().lower() == "true"
    if not on("MOBSTER_READ_REPLICA_MODE"):
        return False
    if (not on("MOBSTER_READ_SCALE_ADMITTED") or not on("MOBSTER_REQUIRE_RESTRICTED_RUNTIME")
            or not on("MOBSTER_DB_POOL_ENABLED") or on("MOBSTER_APPLY_MIGRATIONS")
            or on("MOBSTER_SEARCH_GATEWAY_ENABLED")
            or environ.get("MOBSTER_DB_POOL_MAX_SIZE") not in ("2", "3")):
        raise RuntimeError("read replica requires capacity admission, restricted pool, no migration or discovery")
    return True


class ReadReplicaMiddleware:
    """Defence in depth even if a request bypasses the private load balancer."""

    def __init__(self, application):
        self.application = application

    def __call__(self, environ, start_response):
        if (environ.get("REQUEST_METHOD") == "GET"
                and environ.get("PATH_INFO") in READ_ROUTES | PROBES):
            # Delegate to the identical authoritative authentication, rate
            # limits, database repository, privacy, and response contracts.
            return self.application(environ, start_response)
        body = json.dumps({"code": "primary_required"}, separators=(",", ":")).encode()
        start_response("503 Service Unavailable", [
            ("Content-Type", "application/json"), ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
        ])
        return [body]
