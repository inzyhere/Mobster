"""Live Web videos smoke gate. Normal API calls may schedule discovery.
Nonempty structural results are necessary, not proof of relevance or playback.
"""
import argparse
import json
import sys
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

QUERIES = ("shah rukh khan", "python tutorials", "cricket", "ocean currents", "classical music")
MAX_BYTES = 2 * 1024 * 1024


def probe(base, query, opener=urlopen):
    url = base.rstrip("/") + "/v1/search?" + urlencode(
        {"q": query, "kind": "video", "page": 0, "limit": 10})
    request = Request(url, headers={"Accept": "application/json"})
    with opener(request, timeout=20) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("oversized search response")
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("query") != query:
        raise ValueError("invalid search response")
    rows = data.get("results")
    if not isinstance(rows, list) or len(rows) > 10:
        raise ValueError("invalid results")
    def valid(row):
        if not isinstance(row, dict) or row.get("content_type") != "video":
            return False
        if not isinstance(row.get("url"), str) or not isinstance(row.get("title"), str):
            return False
        url = urlsplit(row["url"])
        return (url.scheme == "https" and bool(url.hostname)
                and not url.username and not url.password
                and bool(row["title"].strip())
                and row.get("playback_policy") == "source_page_only")
    if not all(valid(row) for row in rows):
        raise ValueError("non-video or invalid result")
    return {"query": query, "results": len(rows), "discovery": data.get("discovery"),
            "partial": data.get("partial"), "passed": bool(rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", help="Deployed HTTPS API origin, without /v1")
    args = parser.parse_args()
    base = urlsplit(args.base)
    if (base.scheme != "https" or not base.hostname or base.username or base.password
            or base.path not in ("", "/") or base.query or base.fragment):
        parser.error("expected an HTTPS origin")
    results = []
    for query in QUERIES:
        try:
            results.append(probe(args.base, query))
        except Exception as error:
            results.append({"query": query, "passed": False, "error": type(error).__name__})
    passed = all(result["passed"] for result in results)
    print(json.dumps({"passed": passed, "checks": results}, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
