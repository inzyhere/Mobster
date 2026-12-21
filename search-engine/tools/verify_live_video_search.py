"""Live Web videos smoke gate. Normal API calls may schedule discovery.
Nonempty structural results are necessary, not proof of relevance or playback.
"""
import argparse
import json
from pathlib import Path
import sys
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from mobster.video_search import document_page, identity, public_url, video_navigation_url

QUERIES = ("shah rukh khan", "python tutorials", "cricket", "ocean currents", "classical music")
MAX_BYTES = 2 * 1024 * 1024


def probe(base, query, opener=urlopen, *, timeout=20, refresh=False):
    url = base.rstrip("/") + "/v1/search?" + urlencode(
        {"q": query, "kind": "refresh" if refresh else "video", "page": 0, "limit": 10})
    request = Request(url, headers={"Accept": "application/json"})
    with opener(request, timeout=timeout) as response:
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
        return (bool(public_url(row["url"]))
                and not document_page(row["url"]) and not video_navigation_url(row["url"])
                and bool(row["title"].strip())
                and row.get("playback_policy") == "source_page_only")
    if not all(valid(row) for row in rows):
        raise ValueError("non-video or invalid result")
    identities = [row.get('video_id') for row in rows]
    if any(not isinstance(key, str) or not key for key in identities) or len(set(identities)) != len(identities):
        raise ValueError('missing or duplicate video identity')
    # The HTTP response supplies its own IDs. Independently check the
    # serving ranker's normalized watch identities before counting hits.
    if len({identity(row["url"]) for row in rows}) != len(rows):
        raise ValueError('duplicate watch URL')
    domains = sorted({urlsplit(row['url']).hostname.removeprefix('www.') for row in rows})
    return {"query": query, "results": len(rows), "domains": domains,
            "relevance_judged": False, "discovery": data.get("discovery"),
            "partial": data.get("partial"), "passed": bool(rows),
            "has_more": data.get("has_more", False),
            "supports_refresh": "recheck_after_seconds" in data,
            "recheck_after_seconds": data.get("recheck_after_seconds"),
            "titles": [row['title'] for row in rows]}


def progressive_probe(base, query, *, wait_seconds=30, opener=urlopen,
                      clock=time.monotonic, sleeper=time.sleep):
    started = clock()
    attempts = 0
    refresh = False
    defer = False
    while True:
        remaining = max(0, wait_seconds - (clock() - started))
        # Sleep or scheduler delays can consume the rest of the budget.
        # Only count a deferred read once it actually starts.
        if attempts and remaining <= 0:
            break
        deferred = defer
        result = probe(base, query, opener, timeout=min(20, remaining), refresh=refresh)
        attempts += 1
        if attempts == 1:
            first_count = result['results']
            first_ms = round((clock()-started)*1000)
        remaining = wait_seconds - (clock() - started)
        if (deferred or result['passed'] or result['discovery'] not in ('discovering', 'partial')
                or (result['discovery'] == 'partial' and result['has_more'])
                or remaining <= 2 or attempts >= 10):
            break
        # Once advertised, never fall back to a new submission during a
        # rolling update. An older server still supports its original polls.
        refresh = refresh or result['supports_refresh']
        delay = result['recheck_after_seconds']
        defer = (refresh and not result['has_more'] and type(delay) is int
                 and 10 <= delay <= 95 and delay <= remaining-1
                 and (result['discovery'] == 'partial' or clock()-started >= 20))
        sleeper(delay if defer else min(3, remaining - 1))

    elapsed = clock()-started
    if not result['passed']:
        phase = 'empty'
    elif elapsed > wait_seconds:
        phase = 'late'
    elif attempts == 1:
        phase = 'first'
    else:
        phase = 'deferred' if deferred else 'poll'
    return dict(result, phase=phase, passed=result['passed'] and elapsed <= wait_seconds,
                attempts=attempts, elapsed_ms=round(elapsed*1000),
                first_response_results=first_count, first_response_ms=first_ms,
                deferred_read=deferred)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", help="Deployed HTTPS API origin, without /v1")
    parser.add_argument('--wait-seconds', type=int, default=30,
                        help='Bounded per-query discovery polling budget (5–60 seconds)')
    parser.add_argument('--query', action='append', help='Override default probes; repeat for multiple queries')
    args = parser.parse_args()
    if not 5 <= args.wait_seconds <= 60:
        parser.error('wait-seconds must be between 5 and 60')
    if args.query and (len(args.query) > 10 or any(not q.strip() or len(q) > 100 for q in args.query)):
        parser.error('provide 1–10 nonempty queries, at most 100 characters each')
    base = urlsplit(args.base)
    if (base.scheme != "https" or not base.hostname or base.username or base.password
            or base.path not in ("", "/") or base.query or base.fragment):
        parser.error("expected an HTTPS origin")
    results = []
    for query in args.query or QUERIES:
        try:
            results.append(progressive_probe(args.base, query, wait_seconds=args.wait_seconds))
        except Exception as error:
            results.append({"query": query, "passed": False, "error": type(error).__name__})
    passed = all(result["passed"] for result in results)
    # This is an HTTP smoke test. Distinguish slow and deferred checks
    # from first-response successes in machine-readable output too.
    phases = {phase: sum(r.get('phase', 'error') == phase for r in results)
              for phase in ('first', 'poll', 'deferred', 'late', 'empty', 'error')}
    print(json.dumps({"passed": passed, "phases": phases, "relevance_judged": False,
                      "checks": results}, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
