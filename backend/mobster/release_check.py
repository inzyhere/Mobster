"""Read-only release diagnostics. No migrations or configuration changes."""
import argparse
import json
import os
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request
from .migrations import migration_status


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def probe_search(origin, query):
    parsed = urlsplit(origin)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment):
        raise ValueError("search origin must be an HTTPS origin")
    req = Request(origin.rstrip("/") + "/v1/search?" + urlencode({
        "q": query, "page": 0, "limit": 10, "kind": "web"
    }), headers={"Accept": "application/json", "User-Agent": "Mobster-release-check"})
    with build_opener(NoRedirect()).open(req, timeout=15) as response:
        raw = response.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError("search response exceeds limit")
    payload = json.loads(raw)
    if (not isinstance(payload, dict) or payload.get("query") != query
            or type(payload.get("page")) is not int or payload["page"] != 0
            or type(payload.get("has_more")) is not bool
            or not isinstance(payload.get("results"), list) or len(payload["results"]) > 10):
        raise ValueError("incompatible search contract")
    for result in payload["results"]:
        if not isinstance(result, dict) or not isinstance(result.get("url"), str):
            raise ValueError("invalid search result")
        url = urlsplit(result["url"])
        if url.scheme not in ("https","http") or not url.hostname or url.username is not None or url.password is not None:
            raise ValueError("invalid result destination")
    return {"contractReady": True, "resultCount": len(payload["results"]),
            "hasMore": payload["has_more"], "coverageVerified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", action="store_true")
    parser.add_argument("--auth-schema", action="store_true",
                        help="Read-only legacy migration preconditions or native identity integrity")
    parser.add_argument("--search-origin")
    parser.add_argument("--query", default="robots exclusion protocol")
    args = parser.parse_args()
    if not args.schema and not args.auth_schema and not args.search_origin:
        parser.error("select --schema, --auth-schema or --search-origin")
    result = {}
    failed = False
    if args.schema:
        import psycopg
        with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=10) as connection:
            connection.execute("SET TRANSACTION READ ONLY")
            result["schema"] = migration_status(connection)
        failed = not result["schema"]["ready"]
    if args.auth_schema:
        import psycopg
        from .auth_readiness import auth_schema_status
        with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=10) as connection:
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            result["authSchema"] = auth_schema_status(connection)
        failed = failed or not result["authSchema"]["ready"]
    if args.search_origin:
        try:
            result["search"] = probe_search(args.search_origin, args.query)
        except Exception as exc:
            result["search"] = {"contractReady": False, "errorType": type(exc).__name__}
            failed = True
    print(json.dumps(result, indent=2))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
