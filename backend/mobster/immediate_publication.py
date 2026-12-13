"""Explicit synchronous publication policy for user-attested public media.

The scanner verifies malware safety, not copyright ownership or every content
policy. Rights are accepted under a self-attestation policy; abuse reports
and removal remain available after publication. Never manufacture a scan.
"""
import os
import logging

from .upload_service import UploadStorageUnavailable
from .upload_safety_adapters import create_clamav_scanner, create_ffprobe_extractor
from .upload_outbox_worker import UploadOutboxWorker
from .worker_readiness import tools_ready

MEDIA = {"image/jpeg", "image/png", "image/gif", "image/webp",
         "video/mp4", "video/webm", "audio/mpeg", "audio/mp3"}
LIMIT = 100 * 1024**2
STATEMENT = "2026-12-13-self-attested"

def immediate_tools(storage):
    if os.environ.get("MOBSTER_IMMEDIATE_PUBLICATION", "").lower() != "true":
        raise UploadStorageUnavailable("Immediate publication is not enabled")
    if not all(callable(getattr(storage, name, None)) for name in
               ("promote_object", "get_object_version", "delete_object")):
        raise UploadStorageUnavailable("Immutable upload storage is unavailable")
    scanner, extractor = create_clamav_scanner(), create_ffprobe_extractor()
    if not tools_ready(scanner, extractor):
        raise UploadStorageUnavailable("Media verification unavailable; no upload started")
    return scanner, extractor

def verify_immutable(storage, tools, source, content_id, digest, version, mime):
    """Copy into a non-client-writable key, scan actual copied bytes, then parse metadata."""
    scanner, extractor = tools
    if scanner is None or extractor is None:
        raise UploadStorageUnavailable("Media verification unavailable")
    key = "private/fluxhub/immutable/" + content_id + "/" + digest
    try:
        promoted, observed = storage.promote_object(source, content_id, digest, version)
        if promoted != key or not observed.startswith("sha256:" + digest + ":"):
            raise ValueError("invalid immutable origin")
        evidence = UploadOutboxWorker._validate_evidence(
            scanner.scan(storage=storage, object_key=key, expected_sha256=digest), digest)
        if evidence[3] != "clean":
            raise ValueError("media rejected by scanner")
        duration = UploadOutboxWorker._validate_metadata_result(
            extractor.extract(storage=storage, object_key=key, expected_sha256=digest,
                              mime_type=mime), digest)
        if storage.get_object_version(key, digest) != observed:
            raise ValueError("immutable version changed")
        return key, observed, evidence, duration
    except Exception:
        # Only this newly allocated private immutable key, never a published origin.
        try:
            storage.delete_object(key)
        except Exception:
            logging.getLogger(__name__).warning("Could not clean rejected private copy")
        raise
