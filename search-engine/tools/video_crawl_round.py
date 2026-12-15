#!/usr/bin/env python3
"""Bounded, resumable live video crawl on the operator's machine.

Uses the existing Rust frontier and strict WARC replay. Does not use
provider search APIs or write to Neon. Review seed terms before running.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def crawl_round(binary, data, seeds, snapshot, pages, *, max_seconds=300, seed_only=False, seed_ack=None, run=subprocess.run):
    binary, data, seeds, snapshot = map(lambda p: Path(p).resolve(),
                                        (binary, data, seeds, snapshot))
    if type(pages) is not int or not 1 <= pages <= 1000:
        raise ValueError("pages must be 1..1000")
    if type(max_seconds) is not int or not 1 <= max_seconds <= 86400:
        raise ValueError("max_seconds must be 1..86400")
    if snapshot.exists() or snapshot == data or data in snapshot.parents:
        raise ValueError("snapshot must be a fresh directory outside crawler data")
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise ValueError("build the Rust node first")
    if not seeds.is_file():
        raise ValueError("reviewed seed file required")
    # Never send database credentials or cloud tokens to a crawling process.
    env = {key: os.environ[key] for key in
           ("PATH", "HOME", "TMPDIR", "TMP", "TEMP", "LANG", "LC_ALL",
            "SSL_CERT_FILE", "SSL_CERT_DIR", "LD_LIBRARY_PATH", "PREFIX")
           if key in os.environ}
    def node(*args):
        run([str(binary), *map(str, args)], check=True, env=env)
    data.mkdir(parents=True, exist_ok=True)
    # The existing Rust frontier deduplicates seeds and persists crawl progress.
    # The operator must not run another crawler against this data directory.
    node("init", data)
    node("seed-file", seeds, data, *([seed_ack] if seed_ack is not None else []))
    if seed_ack is not None and not Path(seed_ack).is_file():
        raise RuntimeError("crawler did not return seed acknowledgements; rebuild the node")
    node("crawl-run", "-", pages, data, max_seconds, *(["seed-only"] if seed_only else []))
    node("export-video-snapshot-dir", snapshot, data)
    # Validate every shard with the existing projection parser. No --apply.
    backend_env = dict(env, PYTHONPATH=str(ROOT / "backend"))
    run([sys.executable, "-m", "mobster.crawled_video_snapshot", str(snapshot)],
        cwd=ROOT, check=True, env=backend_env)
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    return {"snapshot": str(snapshot), "exported_records": manifest["records"],
            "shards": manifest["shards"], "crawl_budget": pages,
            "soft_crawl_seconds": max_seconds, "seed_only": seed_only, "database_applied": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--seeds", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--pages", type=int, default=50)
    parser.add_argument("--max-seconds", type=int, default=300, help="soft time budget checked between jobs; export follows")
    parser.add_argument("--seed-only", action="store_true", help="claim depth-zero candidates only; use a fresh frontier")
    parser.add_argument("--reviewed-seeds", action="store_true",
                        help="confirm publisher terms and crawl scope were reviewed")
    args = parser.parse_args()
    if not args.reviewed_seeds:
        parser.error("review publisher terms and confirm --reviewed-seeds")
    print(json.dumps(crawl_round(args.binary, args.data, args.seeds,
                                 args.snapshot, args.pages, max_seconds=args.max_seconds,
                                 seed_only=args.seed_only)))


if __name__ == "__main__":
    main()
