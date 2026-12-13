"""Dedicated remote scanner WSGI entry point. No database or storage credentials.

Deploy behind an HTTPS reverse proxy, single gunicorn worker with two threads,
request body limits and no request-body logging. Signatures must be refreshed
by the host operator using freshclam before serving requests.
"""
import os
from mobster.remote_creator_verification import RemoteVerifierApp
from mobster.upload_safety_adapters import ClamAVScanner, FFprobeMetadataExtractor

key = bytes.fromhex(os.environ["MOBSTER_REMOTE_VERIFIER_KEY_HEX"])
app = RemoteVerifierApp(key,
    ClamAVScanner(database_dir=os.environ.get("MOBSTER_CLAMAV_DATABASE_DIR","/tmp/mobster-clamav"),
                  timeout_seconds=60),
    FFprobeMetadataExtractor(timeout_seconds=20))
