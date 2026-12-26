"""Run a bounded remote upload worker using trusted ClamAV and FFprobe.

Run on an operator-controlled machine with full fresh signature databases.
No production database password or S3 key is needed, only the expiring
worker token. Private media is never logged and temporary bytes are removed.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import requests

try:
    from mobster.remote_upload_worker import MAX_BYTES, PREFIX, SHA
    from mobster.upload_safety_adapters import create_clamav_scanner, create_ffprobe_extractor
except ModuleNotFoundError:
    from backend.mobster.remote_upload_worker import MAX_BYTES, PREFIX, SHA
    from backend.mobster.upload_safety_adapters import create_clamav_scanner, create_ffprobe_extractor


class CachedVerifiedFile:
    def __init__(self, path, digest, size):
        self.path, self.digest, self.size = path, digest, size

    def download_to_file(self, object_key, destination):
        seen = hashlib.sha256()
        size = 0
        with open(self.path, "rb") as src, open(destination, "wb") as dst:
            for part in iter(lambda: src.read(1024 * 1024), b""):
                seen.update(part)
                size += len(part)
                dst.write(part)
        if seen.hexdigest() != self.digest or size != self.size:
            raise ValueError("cached scan bytes changed")
        return {"sha256": seen.hexdigest(), "sizeBytes": size}


def _download(job, path):
    url = urlsplit(job["downloadUrl"])
    size, digest = job["sizeBytes"], job["sha256"]
    if (url.scheme != "https" or not url.hostname or not url.hostname.endswith(".neon.tech")
            or type(size) is not int or not 1 <= size <= MAX_BYTES or not SHA.fullmatch(digest)):
        raise ValueError("invalid signed worker object")
    observed, length = hashlib.sha256(), 0
    # Do not pass the operator bearer token to object storage or follow redirects.
    with requests.get(job["downloadUrl"], stream=True, timeout=(10,90), allow_redirects=False) as response:
        if response.status_code != 200:
            raise RuntimeError("signed media request failed")
        with open(path, "wb") as file:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                length += len(chunk)
                if length > size:
                    raise ValueError("worker object exceeds declared verified size")
                observed.update(chunk)
                file.write(chunk)
    if length != size or observed.hexdigest() != digest:
        raise ValueError("worker object hash or size mismatch")
    return CachedVerifiedFile(path,digest,size)


def call(base, token, action, body):
    response = requests.post(base + PREFIX + action, json=body,
                             headers={"Authorization": "Bearer " + token},
                             timeout=(10,120), allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError(f"worker operation {action} returned HTTP {response.status_code}")
    return response.json()


def drain(base, token, scanner, extractor, max_jobs):
    processed = 0
    for _ in range(max_jobs):
        job = call(base, token, "next", {})["job"]
        if job is None:
            break
        with tempfile.TemporaryDirectory(prefix="mobster-remote-scan-") as directory:
            cache = _download(job, Path(directory) / "verified.bin")
            payload = {"ticket":job["ticket"]}
            if job["event"] == "scan_file":
                payload["scan"] = scanner.scan(storage=cache, object_key="local", expected_sha256=job["sha256"])
            else:
                payload["metadata"] = extractor.extract(storage=cache, object_key="local",
                    expected_sha256=job["sha256"], mime_type=job["mimeType"])
            result = call(base, token, "complete", payload)
            # Only report outcome codes. Do not log identifiers, URLs, findings or bytes.
            codes = {lane: {"state": value.get("state"), "reason": value.get("reason"),
                            "verdict": value.get("verdict")}
                     for lane, value in result.items() if isinstance(value, dict)}
            print("Worker result:", codes or {"state": result.get("state")}, flush=True)
            if not any(value.get("state") == "completed" for value in codes.values()):
                raise RuntimeError("worker could not commit current job; retry later")
            processed += 1
    print(f"Remote worker batch finished: {processed} jobs", flush=True)
    return processed


def main():
    parser = argparse.ArgumentParser(description="Mobster expiring operator upload worker")
    parser.add_argument("--check", action="store_true", help="Check actual local tools and signature resources")
    parser.add_argument("--max-jobs", type=int, default=24)
    args = parser.parse_args()
    if not 1 <= args.max_jobs <= 32:
        parser.error("max-jobs must be 1 to 32")
    scanner, extractor = create_clamav_scanner(), create_ffprobe_extractor()
    if not scanner.preflight() or not extractor.preflight():
        raise RuntimeError("trusted scanner or metadata extractor preflight failed")
    if args.check:
        print("Trusted scanner and metadata extractor ready", flush=True)
        return
    base = os.environ.get("MOBSTER_REMOTE_UPLOAD_WORKER_URL", "").rstrip("/")
    parsed = urlsplit(base)
    token = os.environ.get("MOBSTER_REMOTE_UPLOAD_WORKER_TOKEN", "")
    if parsed.scheme != "https" or not parsed.hostname or parsed.path or parsed.query or not SHA.fullmatch(token):
        raise RuntimeError("HTTPS worker API and temporary operator credential required")
    drain(base, token, scanner, extractor, args.max_jobs)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("Remote worker stopped:", type(error).__name__, flush=True)
        raise SystemExit(1) from None
