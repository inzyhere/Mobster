#!/usr/bin/env python3
"""Export ranked host seeds from Common Crawl's experimental host index.

The host-index dataset is a seed-discovery aid, not a search index. It is
published by Common Crawl and may change schema or availability. The script
reads the small paths manifest locally and lets DuckDB scan only the selected
crawl partition from public Parquet files over HTTPS.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import re
import sys
import urllib.request
from pathlib import Path
from typing import Iterable

PATHS_URL = "https://data.commoncrawl.org/projects/host-index-testing/v2.paths.gz"
DATA_BASE = "https://data.commoncrawl.org/"
MAX_PATHS_BYTES = 32 * 1024 * 1024
MAX_PATHS = 100_000
CRAWL_RE = re.compile(r"^CC-MAIN-\d{4}-\d{2}$")


def load_paths(path: Path) -> list[str]:
    if path.stat().st_size > MAX_PATHS_BYTES:
        raise ValueError(f"paths manifest exceeds {MAX_PATHS_BYTES} bytes")
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", errors="strict") as stream:
        values = []
        for raw in stream:
            item = raw.strip()
            if not item or item.startswith("#"):
                continue
            if item.startswith("/") or "\\" in item or "%" in item:
                raise ValueError(f"unsafe parquet path in manifest: {item[:160]}")
            parts = item.split("/")
            if any(part in ("", ".", "..") for part in parts):
                raise ValueError(f"unsafe parquet path in manifest: {item[:160]}")
            if not item.endswith(".parquet"):
                continue
            values.append(DATA_BASE + item)
            if len(values) > MAX_PATHS:
                raise ValueError(f"paths manifest exceeds {MAX_PATHS} parquet files")
    if not values:
        raise ValueError("paths manifest contains no parquet files")
    return values


def download_paths(destination: Path) -> None:
    request = urllib.request.Request(
        PATHS_URL,
        headers={"User-Agent": "MobsterSearchSeedExporter/0.1 (Common Crawl host-index client)"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        length = response.headers.get("Content-Length")
        if length and int(length) > MAX_PATHS_BYTES:
            raise ValueError("remote paths manifest exceeds size limit")
        data = response.read(MAX_PATHS_BYTES + 1)
    if len(data) > MAX_PATHS_BYTES:
        raise ValueError("remote paths manifest exceeds size limit")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)


def sql_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def export_hosts(paths: Iterable[str], output: Path, crawl: str | None,
                 limit: int, min_pages: int, memory_limit: str) -> str:
    try:
        import duckdb
    except ImportError as exc:
        raise RuntimeError("Install DuckDB first: python -m pip install 'duckdb>=1.4'") from exc

    path_list = list(paths)
    if not path_list:
        raise ValueError("no Common Crawl parquet paths supplied")
    con = duckdb.connect()
    con.execute("SET http_retries = 10")
    con.execute("SET http_retry_wait_ms = 2000")
    con.execute("SET enable_object_cache = true")
    con.execute("SET threads = 2")
    if not re.fullmatch(r"[1-9][0-9]*(?:MB|GB|TB)", memory_limit, re.IGNORECASE):
        raise ValueError("memory limit must look like 512MB, 2GB or 1TB")
    con.execute("SET memory_limit = " + sql_string(memory_limit))
    con.execute("SET preserve_insertion_order = false")

    if crawl is None:
        row = con.execute(
            "SELECT max(crawl) FROM read_parquet(?, hive_partitioning=true, union_by_name=true)",
            [path_list],
        ).fetchone()
        crawl = row[0] if row else None
    if not crawl or not CRAWL_RE.fullmatch(crawl):
        raise ValueError(f"no valid CC-MAIN crawl partition found: {crawl!r}")

    query = """
        SELECT
            lower(url_host_registered_domain) AS host,
            max(coalesce(hcrank10, 0)) AS authority,
            sum(coalesce(fetch_200, 0)) AS successful_pages
        FROM read_parquet(?, hive_partitioning=true, union_by_name=true)
        WHERE crawl = ?
          AND url_host_registered_domain IS NOT NULL
          AND length(url_host_registered_domain) BETWEEN 1 AND 253
          AND fetch_200 >= ?
        GROUP BY 1
        ORDER BY authority DESC, successful_pages DESC, host ASC
        LIMIT ?
    """
    rows = con.execute(query, [path_list, crawl, int(min_pages), int(limit)]).fetchall()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["host", "authority", "successful_pages"])
        for host, authority, pages in rows:
            # Existing Mobster CLI performs strict URL normalization and
            # rejects private/reserved targets before adding a seed.
            if not isinstance(host, str) or not host or any(ch.isspace() for ch in host):
                continue
            writer.writerow([host, authority, pages])
    con.close()
    return crawl


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paths-file", type=Path, default=Path("cc-host-index-v2.paths.gz"))
    parser.add_argument("--output", type=Path, default=Path("common-crawl-hosts.csv"))
    parser.add_argument("--crawl", help="CC-MAIN-YYYY-WW partition; default: newest in manifest")
    parser.add_argument("--limit", type=int, default=50_000, help="maximum host seeds (1..200000)")
    parser.add_argument("--min-pages", type=int, default=1, help="minimum successful page captures per host")
    parser.add_argument("--memory-limit", default="2GB", help="DuckDB memory cap")
    parser.add_argument("--download-manifest", action="store_true", help="download the public host-index paths manifest")
    args = parser.parse_args()

    if not 1 <= args.limit <= 200_000 or args.min_pages < 1:
        parser.error("--limit must be 1..200000 and --min-pages must be positive")
    if args.download_manifest or not args.paths_file.exists():
        print(f"Downloading Common Crawl host-index manifest to {args.paths_file}", file=sys.stderr)
        download_paths(args.paths_file)

    try:
        paths = load_paths(args.paths_file)
        crawl = export_hosts(paths, args.output, args.crawl, args.limit,
                             args.min_pages, args.memory_limit)
    except Exception as exc:
        print(f"seed export failed: {exc}", file=sys.stderr)
        return 1
    print(f"Exported up to {args.limit} host seeds from {crawl} to {args.output}")
    print("These are discovery seeds only; Mobster must still crawl, obey robots.txt and index each page.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
