"""Extract diverse candidate watch-page URLs from local Common Crawl URL-index Parquet.

No search provider calls, media downloads, remote SQL, database writes or index
admission. All candidates must be reviewed and live-crawled by Mobster.
"""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

MAX_FILES = 16
MAX_INPUT_BYTES = 2 * 1024**3
MAX_SEEDS = 10000

# Match path segments, not arbitrary substrings in hostnames or query values.
WATCH = r'/(watch|watch-online|video|videos|episode|episodes|shorts|reel|reels|talks|w)/[^/]+'
DOCUMENT = r'/(wiki|blog|blogs|article|articles|news|forums|forum|posts|threads|signup|subscribe)(/|$)'


def select_candidates(connection, paths, limit, per_domain):
    if not 1 <= limit <= MAX_SEEDS or not 1 <= per_domain <= 50:
        raise ValueError("invalid candidate budget")
    return connection.execute("""
        WITH candidates AS (
            SELECT url, lower(url_host_registered_domain) AS domain,
                   max(fetch_time) AS captured
            FROM read_parquet(?)
            WHERE fetch_status=200 AND content_mime_type='text/html'
              AND url_protocol='https' AND url_host_registered_domain IS NOT NULL
              AND length(url) BETWEEN 1 AND 2048
              AND NOT regexp_matches(lower(url_path), ?)
              AND (regexp_matches(lower(url_path), ?)
                   OR (lower(url_path)='/watch' AND regexp_matches(coalesce(url_query,''),'(^|&)v=[A-Za-z0-9_-]+(&|$)')))
            GROUP BY url, lower(url_host_registered_domain)
        ), balanced AS (
            SELECT url, domain, captured,
                   row_number() OVER (PARTITION BY domain ORDER BY captured DESC NULLS LAST,url) AS slot
            FROM candidates
        )
        SELECT url, domain FROM balanced WHERE slot<=?
        ORDER BY slot, domain, url LIMIT ?
        """, [list(map(str, paths)), DOCUMENT, WATCH, per_domain, limit]).fetchall()


def export_candidates(rows, output):
    urls = set()
    domains = set()
    with output.open("x", encoding="utf-8") as stream:
        for url, domain in rows:
            if not isinstance(url, str) or any(c.isspace() or ord(c)<32 or c=="\\" for c in url):
                continue
            try:
                parsed = urlsplit(url)
                if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.port not in (None,443):
                    continue
            except ValueError:
                continue
            if url in urls:
                continue
            urls.add(url)
            domains.add(domain)
            stream.write(url+"\n")
    return {"candidate_urls": len(urls), "registered_domains": len(domains),
            "indexed": False, "database_applied": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parquet", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=1000)
    parser.add_argument("--per-domain", type=int, default=10)
    args = parser.parse_args()
    paths = [p.resolve() for p in args.parquet]
    if (not 1 <= len(paths) <= MAX_FILES or len(set(paths)) != len(paths)
            or any(not p.is_file() or p.suffix != ".parquet" for p in paths)
            or sum(p.stat().st_size for p in paths) > MAX_INPUT_BYTES):
        parser.error("provide up to 16 local Parquet files, total <=2 GiB")
    import duckdb
    with duckdb.connect() as db:
        db.execute("SET threads=2")
        db.execute("SET memory_limit='256MB'")
        db.execute("SET max_temp_directory_size='512MB'")
        rows = select_candidates(db, paths, args.limit, args.per_domain)
    print(json.dumps(export_candidates(rows, args.output)))


if __name__ == "__main__":
    main()
