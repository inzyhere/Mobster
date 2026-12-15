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
        "q": query, "page": 0, "limit": 10, "kind": "video"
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
    from .video_search import public_url, document_page, video_navigation_url, identity
    import hashlib
    import re
    seen=set()
    for result in payload["results"]:
        if not isinstance(result, dict) or not isinstance(result.get("url"), str):
            raise ValueError("invalid search result")
        url=public_url(result["url"])
        if (not url or document_page(url) or video_navigation_url(url)
                or result.get("content_type")!="video"
                or result.get("playback_policy")!="source_page_only"
                or not isinstance(result.get("title"),str) or not result["title"].strip()):
            raise ValueError("non-video or invalid search result")
        key=identity(url)
        if key in seen or result.get("video_id")!=hashlib.sha256(key.encode()).hexdigest():
            raise ValueError("duplicate or invalid canonical video identity")
        seen.add(key)
    cursor=payload.get("next_cursor")
    if payload["has_more"]:
        if not isinstance(cursor,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,2048}",cursor):
            raise ValueError("missing or invalid search continuation")
    elif cursor is not None:
        raise ValueError("unexpected search continuation")
    return {"contractReady": True, "resultCount": len(payload["results"]),
            "hasMore": payload["has_more"], "coverageVerified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", action="store_true")
    parser.add_argument("--auth-schema", action="store_true",
                        help="Read-only legacy migration preconditions or native identity integrity")
    parser.add_argument("--worker", action="store_true",
                        help="Read-only storage, schema and local scanner checks")
    parser.add_argument("--search-origin")
    parser.add_argument("--query", default="robots exclusion protocol")
    args = parser.parse_args()
    if not args.schema and not args.auth_schema and not args.search_origin and not args.worker:
        parser.error("select --schema, --auth-schema, --worker or --search-origin")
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
    if args.worker:
        try:
            import psycopg
            from .neon_object_storage import NeonObjectStorage
            from .upload_safety_adapters import create_clamav_scanner, create_ffprobe_extractor
            from .worker_readiness import check_worker_dependencies, tools_ready
            with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=10) as connection:
                connection.execute("SET TRANSACTION READ ONLY")
                result["worker"] = check_worker_dependencies(connection, NeonObjectStorage.from_environment())
            result["worker"]["localTools"] = tools_ready(create_clamav_scanner(), create_ffprobe_extractor())
            result["worker"]["ready"] = result["worker"]["ready"] and result["worker"]["localTools"]
        except Exception as exc:
            result["worker"] = {"ready": False, "errorType": type(exc).__name__}
        failed = failed or not result["worker"]["ready"]
    if args.search_origin:
        try:
            result["search"] = probe_search(args.search_origin, args.query)
            failed = failed or result["search"]["resultCount"] == 0
        except Exception as exc:
            result["search"] = {"contractReady": False, "errorType": type(exc).__name__}
            failed = True
    print(json.dumps(result, indent=2))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
