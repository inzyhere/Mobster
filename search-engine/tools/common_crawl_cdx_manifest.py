#!/usr/bin/env python3
"""Build Mobster's bounded WARC records.csv from Common Crawl's CDXJ API.

The API is rate-limited. This client is deliberately serial, sleeps between
requests, retries 429/503 responses with backoff, and caps hosts/records.
"""
from __future__ import annotations

import argparse
import csv
import ipaddress
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

COLLECTIONS_URL = "https://index.commoncrawl.org/collinfo.json"
INDEX_BASE = "https://index.commoncrawl.org"
USER_AGENT = "MobsterSearchBootstrap/0.1 (polite Common Crawl CDXJ client)"
HOST_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(?:\.(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?))*$", re.IGNORECASE)
MAX_RESPONSE_BYTES = 8 * 1024 * 1024


def normalize_host(raw: str) -> str:
    host = raw.strip().rstrip(".").lower()
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError(f"invalid IDN host: {raw!r}") from exc
    if not HOST_RE.fullmatch(host) or ".." in host:
        raise ValueError(f"invalid host seed: {raw!r}")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError(f"IP address is not a valid host seed: {raw!r}")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError(f"local hostname is not a valid host seed: {raw!r}")
    return host


def parse_cdx_line(line: str) -> tuple[str, str, int, int] | None:
    try:
        record: dict[str, Any] = json.loads(line)
        url = record["url"]
        filename = record["filename"]
        offset = int(record["offset"])
        length = int(record["length"])
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return None
    if (not isinstance(filename, str) or len(filename) > 2048
            or not filename.startswith("crawl-data/") or not filename.endswith(".warc.gz")):
        return None
    if (".." in filename or "\\" in filename or "%" in filename
            or "?" in filename or "#" in filename
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in filename)
            or any(not part for part in filename.split("/"))):
        return None
    if offset < 0 or length < 1 or length > 12 * 1024 * 1024 or offset > (2**64 - 1) - (length - 1):
        return None
    return url, filename, offset, length


def request_text(url: str, timeout: int = 30) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(MAX_RESPONSE_BYTES + 1)
    if len(data) > MAX_RESPONSE_BYTES:
        raise ValueError("Common Crawl CDX response exceeded 8 MiB")
    return data.decode("utf-8", errors="strict")


def latest_collection() -> str:
    data = json.loads(request_text(COLLECTIONS_URL))
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise ValueError("Common Crawl returned an invalid collection list")
    collection = data[0].get("id")
    if not isinstance(collection, str) or not re.fullmatch(r"CC-MAIN-\d{4}-\d{2}", collection):
        raise ValueError("Common Crawl returned an invalid latest collection ID")
    return collection


def query_url(collection: str, pattern: str, limit: int) -> str:
    params = [
        ("url", pattern),
        ("output", "json"),
        ("filter", "status:200"),
        ("filter", "mime:text/html"),
        ("fl", "url,filename,offset,length"),
        ("collapse", "urlkey"),
        ("limit", str(limit)),
    ]
    return f"{INDEX_BASE}/{collection}-index?{urllib.parse.urlencode(params)}"


def fetch_host_records(collection: str, host: str, limit: int,
                       delay: float, seen: set[str]) -> list[tuple[str, str, int, int]]:
    results: list[tuple[str, str, int, int]] = []
    # Separate apex and subdomain prefixes; Common Crawl's wildcard syntax
    # distinguishes host/* from *.host/*.
    for pattern in (f"{host}/*", f"*.{host}/*"):
        url = query_url(collection, pattern, limit)
        for attempt in range(5):
            try:
                body = request_text(url)
                break
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    body = ""
                    break
                if exc.code not in (429, 503) or attempt == 4:
                    raise
                time.sleep(min(60.0, delay * (2 ** (attempt + 1))))
            finally:
                # Never parallelize or hammer the public CDX endpoint.
                pass
        for line in body.splitlines():
            parsed = parse_cdx_line(line)
            if parsed is None or parsed[0] in seen:
                continue
            seen.add(parsed[0])
            results.append(parsed)
            if len(results) >= limit:
                break
        time.sleep(delay)
        if len(results) >= limit:
            break
    return results


def read_hosts(path: Path, max_hosts: int) -> list[str]:
    hosts: list[str] = []
    seen: set[str] = set()
    with path.open("r", encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or "host" not in reader.fieldnames:
            raise ValueError("seed CSV must have a 'host' header")
        for row in reader:
            raw = row.get("host") or ""
            try:
                host = normalize_host(raw)
            except ValueError:
                continue
            if host not in seen:
                seen.add(host)
                hosts.append(host)
            if len(hosts) >= max_hosts:
                break
    return hosts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=Path, default=Path("common-crawl-hosts.csv"))
    parser.add_argument("--output", type=Path, default=Path("common-crawl-records.csv"))
    parser.add_argument("--crawl", help="Common Crawl collection ID; default: latest")
    parser.add_argument("--max-hosts", type=int, default=50)
    parser.add_argument("--records-per-host", type=int, default=50)
    parser.add_argument("--delay-seconds", type=float, default=1.2)
    args = parser.parse_args()

    if not 1 <= args.max_hosts <= 500 or not 1 <= args.records_per_host <= 500:
        parser.error("--max-hosts and --records-per-host must be 1..500")
    if args.delay_seconds < 1.0:
        parser.error("--delay-seconds must be at least 1.0 to respect the public index service")

    try:
        collection = args.crawl or latest_collection()
        if not re.fullmatch(r"CC-MAIN-\d{4}-\d{2}", collection):
            raise ValueError("invalid collection ID")
        hosts = read_hosts(args.seeds, args.max_hosts)
        if not hosts:
            raise ValueError("no valid hosts found in seed CSV")

        args.output.parent.mkdir(parents=True, exist_ok=True)
        seen: set[str] = set()
        written = 0
        with args.output.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["url", "filename", "offset", "length"])
            for number, host in enumerate(hosts, 1):
                records = fetch_host_records(collection, host, args.records_per_host,
                                             args.delay_seconds, seen)
                writer.writerows(records)
                written += len(records)
                print(f"[{number}/{len(hosts)}] {host}: {len(records)} HTML captures", file=sys.stderr)
        print(f"Wrote {written} WARC record references from {collection} to {args.output}")
        print("This manifest contains archive references, not page contents. Import it with Mobster's bounded common-crawl-import command.")
        return 0
    except Exception as exc:
        print(f"CDX manifest generation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
