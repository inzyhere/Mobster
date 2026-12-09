#!/usr/bin/env python3
"""Measure Mobster's cross-process index maintenance lock under local load.

Uses only Python's standard library. It creates an isolated temporary index,
starts the loopback search node, issues concurrent search requests, and runs
JSONL ingestion in separate processes to contend for the exclusive lock.
No existing Mobster data directory is opened or modified.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter


TIMING_RE = re.compile(
    r'operation="?([a-z_]+)"?\s+wait_us="?(\d+)"?\s+hold_us="?(\d+)"?'
)


def run_cli(binary: str, *args: str, env: dict[str, str]) -> str:
    completed = subprocess.run(
        [binary, *args],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"command failed ({completed.returncode}): {binary} {' '.join(args)}\n"
            f"{completed.stdout[-6000:]}"
        )
    return completed.stdout


def wait_for_server(base_url: str, process: subprocess.Popen[str], timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("search server exited during startup")
        try:
            with urllib.request.urlopen(base_url + "/healthz", timeout=1.0) as response:
                if response.status == 200:
                    return
        except (OSError, urllib.error.URLError):
            time.sleep(0.1)
    raise TimeoutError("search server did not become healthy within 20 seconds")


def percentile(values: list[int], fraction: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round((len(ordered) - 1) * fraction)))
    return ordered[index]


def print_timing_summary(label: str, samples: list[tuple[int, int]]) -> None:
    waits = [sample[0] for sample in samples]
    holds = [sample[1] for sample in samples]
    if not samples:
        print(f"{label}: no timing samples captured")
        return
    print(
        f"{label}: n={len(samples)} | "
        f"wait_us p50/p95/p99={percentile(waits, .50)}/"
        f"{percentile(waits, .95)}/{percentile(waits, .99)} | "
        f"hold_us p50/p95/p99={percentile(holds, .50)}/"
        f"{percentile(holds, .95)}/{percentile(holds, .99)} | "
        f"hold_mean_us={statistics.fmean(holds):.1f}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, help="path to a built mobster-search executable")
    parser.add_argument("--fixture", required=True, help="JSONL corpus used for initial and repeated ingestion")
    parser.add_argument("--query", default="video", help="search query present in the fixture")
    parser.add_argument("--searchers", type=int, default=4, help="concurrent search workers (1-4)")
    parser.add_argument("--duration", type=float, default=30.0, help="search workload duration in seconds")
    parser.add_argument("--maintenance-runs", type=int, default=3, help="number of separate ingestion processes")
    args = parser.parse_args()

    if not 1 <= args.searchers <= 4:
        parser.error("--searchers must be between 1 and 4 (the node has four query slots)")
    if args.duration <= 0 or args.maintenance_runs < 1:
        parser.error("--duration must be positive and --maintenance-runs at least 1")

    binary = os.path.abspath(args.binary)
    fixture = os.path.abspath(args.fixture)
    if not os.path.isfile(binary) or not os.access(binary, os.X_OK):
        parser.error(f"--binary is not an executable file: {binary}")
    if not os.path.isfile(fixture) or os.path.getsize(fixture) == 0:
        parser.error(f"--fixture must be a non-empty file: {fixture}")

    env = os.environ.copy()
    env["RUST_LOG"] = "mobster::index_lock=debug,info"

    with tempfile.TemporaryDirectory(prefix="mobster-lock-contention-") as temporary:
        data_dir = os.path.join(temporary, "data")
        run_cli(binary, "init", data_dir, env=env)
        run_cli(binary, "ingest-jsonl", fixture, data_dir, env=env)

        server_log_path = os.path.join(temporary, "server.log")
        server_log = open(server_log_path, "w", encoding="utf-8")
        process = subprocess.Popen(
            [binary, "serve", data_dir, "127.0.0.1:18787"],
            env=env,
            stdout=server_log,
            stderr=subprocess.STDOUT,
            text=True,
        )
        base_url = "http://127.0.0.1:18787"
        search_counts: Counter[str] = Counter()
        maintenance_outputs: list[str] = []
        stop_at = time.monotonic() + args.duration
        errors: list[str] = []

        def search_worker() -> None:
            encoded_query = urllib.parse.urlencode({"q": args.query, "limit": "10"})
            url = f"{base_url}/v1/search?{encoded_query}"
            while time.monotonic() < stop_at:
                try:
                    with urllib.request.urlopen(url, timeout=5.0) as response:
                        search_counts[str(response.status)] += 1
                        response.read()
                except urllib.error.HTTPError as error:
                    search_counts[str(error.code)] += 1
                    error.read()
                except Exception as error:  # keep load workers alive; report at end
                    search_counts["error"] += 1
                    errors.append(str(error))
                    time.sleep(0.05)

        try:
            wait_for_server(base_url, process)
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.searchers + 1) as pool:
                searches = [pool.submit(search_worker) for _ in range(args.searchers)]

                def maintenance_worker() -> None:
                    for _ in range(args.maintenance_runs):
                        if time.monotonic() >= stop_at:
                            break
                        try:
                            output = run_cli(binary, "ingest-jsonl", fixture, data_dir, env=env)
                            maintenance_outputs.append(output)
                        except Exception as error:
                            errors.append(str(error))
                            break

                maintenance = pool.submit(maintenance_worker)
                concurrent.futures.wait(searches + [maintenance])
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            server_log.close()

        with open(server_log_path, encoding="utf-8", errors="replace") as stream:
            combined_logs = stream.read()
        combined_logs += "\n" + "\n".join(maintenance_outputs)
        grouped: dict[str, list[tuple[int, int]]] = {}
        for operation, wait_us, hold_us in TIMING_RE.findall(combined_logs):
            grouped.setdefault(operation, []).append((int(wait_us), int(hold_us)))

        print("Mobster local index-lock contention run")
        print(f"Search HTTP responses: {dict(search_counts)}")
        print(f"Maintenance ingestion processes completed: {len(maintenance_outputs)}")
        for operation in ("search", "status", "exclusive_maintenance"):
            print_timing_summary(operation, grouped.get(operation, []))
        if errors:
            print(f"Errors ({len(errors)}; first 3):")
            for error in errors[:3]:
                print(f"- {error}")
        if not grouped.get("search") or not grouped.get("exclusive_maintenance"):
            print("INCOMPLETE: both search and exclusive_maintenance samples are required.")
            return 2
        if search_counts.get("200", 0) == 0:
            print("INCOMPLETE: no successful search responses were recorded.")
            return 2
        print("Note: this is a local synthetic workload; repeat with representative corpus sizes before changing lock design.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
