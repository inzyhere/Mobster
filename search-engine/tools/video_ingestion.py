#!/usr/bin/env python3
"""Bounded ingestion from local discovery candidates and explicitly reviewed hosts.

The Rust frontier is the resume checkpoint. Unknown publishers are inventory
only. This command never applies a snapshot to a database.
"""
import argparse
from collections import Counter
from contextlib import closing
import fcntl
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
from urllib.parse import urlsplit, unquote, parse_qsl

from video_crawl_round import crawl_round

MAX_LINES = 10000
MAX_BYTES = 24 * 1024 * 1024
# Match the Rust crawl-run freshness policy. Idle workers must still wake
# for previously completed explicit seeds that are due for re-observation.
RECRAWL_AGE_SECONDS = 7 * 24 * 60 * 60


def read_lines(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("candidate file too large")
    lines = raw.decode("utf-8").splitlines()
    if len(lines) > MAX_LINES:
        raise ValueError("too many input lines")
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def candidate_host(url):
    if len(url) > 2048 or any(c.isspace() or ord(c) < 32 or c == "\\" for c in url):
        return None
    try:
        p = urlsplit(url)
        if (p.scheme != "https" or not p.hostname or p.username is not None
                or p.password is not None or p.port not in (None, 443)):
            return None
        return p.hostname.lower()
    except ValueError:
        return None


def inventory(lines):
    return Counter(host for url in dict.fromkeys(lines) if (host := candidate_host(url)))


def is_navigation(url):
    p=urlsplit(url)
    return (bool(set(unquote(p.path).casefold().split("/")) &
                 {"search","category","categories","tag","tags","hashtags","playlist","playlists"})
            or any(k.casefold() in {"search","search_query","title_op","sort","order","page","offset"}
                   for k,_ in parse_qsl(p.query,keep_blank_values=True)))


def select(lines, approved):
    return [url for url in dict.fromkeys(lines)
            if candidate_host(url) in approved and not is_navigation(url)]


def frontier_status(data, approved, now=None):
    path = data / "frontier.sqlite"
    if not path.exists():
        return {"ready": 0, "pending": 0, "done": 0, "failed": 0}
    now = int(time.time()) if now is None else now
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        hosts = {h for h, in db.execute("SELECT DISTINCT host FROM frontier WHERE depth=0")}
        if not hosts <= approved:
            raise ValueError("existing seed frontier includes unapproved hosts; use a dedicated data directory or review the full existing scope")
        ready, pending, done, failed = db.execute("""
            SELECT COALESCE(SUM(CASE WHEN
                ((f.state='queued' AND f.next_fetch_at<=?1) OR
                (f.state='leased' AND f.lease_until<=?1) OR
                (f.state='done' AND f.completed_at IS NOT NULL AND f.completed_at<=?2))
                AND COALESCE(o.next_allowed_at,0)<=?1
                AND NOT EXISTS (SELECT 1 FROM frontier a
                    WHERE (a.host=f.host OR a.host='www.'||f.host OR f.host='www.'||a.host)
                    AND a.state='leased' AND a.lease_until>?1 AND a.url<>f.url)
                THEN 1 ELSE 0 END),0),
                COALESCE(SUM(state IN ('queued','leased')),0),
                COALESCE(SUM(state='done'),0),COALESCE(SUM(state='failed'),0)
            FROM frontier f LEFT JOIN origin_schedule o ON o.host=f.host WHERE f.depth=0
        """, (now,now-RECRAWL_AGE_SECONDS)).fetchone()
    return dict(ready=ready,pending=pending,done=done,failed=failed)


def ingest(binary, data, exports, lines, approved, *, rounds=3, pages=100, seconds=300,
           min_free_mib=512, run=crawl_round):
    if not 1 <= rounds <= 20 or not 1 <= pages <= 1000 or not 1 <= seconds <= 3600:
        raise ValueError("invalid ingestion budget")
    if not 128 <= min_free_mib <= 16384:
        raise ValueError("invalid disk reserve")
    data, exports = Path(data).resolve(), Path(exports).resolve()
    if exports == data or data in exports.parents:
        raise ValueError("exports must be outside crawler data")
    seeds = select(lines, approved)
    data.mkdir(parents=True, exist_ok=True)
    exports.mkdir(parents=True, exist_ok=True)
    with (data / ".video-ingestion.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        status=frontier_status(data, approved)
        if not seeds and not status["ready"]:
            raise ValueError("no candidates or due frontier work in reviewed scope")
        with tempfile.TemporaryDirectory(prefix="ingestion-", dir=exports) as temp:
            seed_file = Path(temp) / "seeds.txt"
            seed_file.write_text("\n".join(seeds) + "\n", encoding="utf-8")
            latest = None
            acknowledged=set()
            for i in range(rounds):
                if min(shutil.disk_usage(data).free, shutil.disk_usage(exports).free) < min_free_mib * 1024**2:
                    raise RuntimeError("disk reserve reached before next round")
                # A new directory per export; completed exports remain immutable.
                target = exports / ("snapshot-" + str(time.time_ns()))
                ack_file=Path(temp)/f"ack-{i}.json"
                latest = run(binary, data, seed_file, target, pages,
                             max_seconds=seconds, seed_only=True, seed_ack=ack_file)
                # Test doubles may omit the report; the real crawl_round requires it.
                if ack_file.exists():
                    if ack_file.stat().st_size>MAX_BYTES:
                        raise ValueError("oversized seed acknowledgement")
                    ack=json.loads(ack_file.read_text())
                    if not isinstance(ack,list) or any(not isinstance(u,str) for u in ack) or not set(ack)<=set(seeds):
                        raise ValueError("invalid seed acknowledgement")
                    acknowledged.update(ack)
                status = frontier_status(data, approved)
                print(json.dumps({"round": i+1, "frontier": status, **latest}), flush=True)
                # Future retries stay persisted; do not busy-loop.
                if status["ready"] == 0:
                    break
        return {**latest,"acknowledged_seeds":sorted(acknowledged)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidates", type=Path)
    parser.add_argument("--approved-hosts", type=Path)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--data", type=Path)
    parser.add_argument("--exports", type=Path)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--pages", type=int, default=100)
    parser.add_argument("--seconds", type=int, default=300)
    parser.add_argument("--min-free-mib", type=int, default=512)
    args = parser.parse_args()
    lines = read_lines(args.candidates)
    counts = inventory(lines)
    if not args.run:
        for host, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])):
            print(f"{host}\t{count}")
        print(json.dumps({"hosts": len(counts), "candidates": sum(counts.values()),
                          "database_applied": False, "publisher_review_required": True}))
        return
    if not all((args.approved_hosts, args.binary, args.data, args.exports)):
        parser.error("--run requires --approved-hosts, --binary, --data and --exports")
    approved = set(read_lines(args.approved_hosts))
    if not approved or any(candidate_host("https://" + h) != h for h in approved):
        parser.error("approved hosts must be exact lowercase hostnames, one per line")
    ingest(args.binary, args.data, args.exports, lines, approved,
           rounds=args.rounds,pages=args.pages,seconds=args.seconds,min_free_mib=args.min_free_mib)


if __name__ == "__main__":
    main()
