"""Read and verify an exact completed creator object version.

Never resolve a mutable latest object or expose a presigned read URL. This is
a verification primitive, not a publication or catalogue integration.
"""
import hashlib
import re
import tempfile
import os

from .creator_cloud_onboarding import CloudConsentError
from .upload_policy import processing_limit
from .worker_readiness import tools_ready


class CreatorMediaRejected(CloudConsentError):
    """Verified bytes failed a definitive media or malware policy."""


class PinnedCreatorObject:
    def __init__(self, transfer, target, version_id, expected_sha256):
        transfer._check(target)
        if (not isinstance(version_id,str) or not 1 <= len(version_id) <= 1024
                or version_id == "null" or any(ord(c)<33 or ord(c)>126 for c in version_id)):
            raise CloudConsentError("exact object version unavailable")
        if not isinstance(expected_sha256,str) or not re.fullmatch(r"[0-9a-f]{64}",expected_sha256):
            raise CloudConsentError("invalid media fingerprint")
        if target.size_bytes > processing_limit():
            raise CloudConsentError("media exceeds verification capacity")
        self.client, self.target = transfer.client, target
        self.version, self.digest = version_id, expected_sha256

    def download_to_file(self, object_key, destination):
        if object_key != self.target.key:
            raise CloudConsentError("object identity mismatch")
        response = self.client.get_object(Bucket=self.target.bucket, Key=self.target.key,
                                          VersionId=self.version)
        body = response["Body"]
        total = 0
        digest = hashlib.sha256()
        try:
            if (response.get("VersionId") != self.version
                    or response.get("ContentLength") != self.target.size_bytes):
                raise CloudConsentError("object version or size mismatch")
            with open(destination,"wb") as output:
                for chunk in body.iter_chunks(chunk_size=1024**2):
                    total += len(chunk)
                    if total > self.target.size_bytes:
                        raise CloudConsentError("object exceeds reserved size")
                    digest.update(chunk)
                    output.write(chunk)
            if total != self.target.size_bytes or digest.hexdigest() != self.digest:
                raise CloudConsentError("object fingerprint mismatch")
            return {"sha256":self.digest,"sizeBytes":total}
        finally:
            body.close()


class LocalVerifiedObject:
    """Private worker spool. Existing scanner/extractor adapters consume the
    same verified bytes without another creator-provider GET.
    """
    def __init__(self, source_path, key, digest, size):
        self.source_path, self.key, self.digest, self.size = source_path, key, digest, size

    def download_to_file(self, object_key, destination):
        if object_key != self.key:
            raise CloudConsentError("object identity mismatch")
        digest = hashlib.sha256()
        total = 0
        with open(self.source_path, "rb") as source, open(destination, "wb") as output:
            while True:
                chunk = source.read(1024**2)
                if not chunk:
                    break
                total += len(chunk)
                if total > self.size:
                    raise CloudConsentError("local spool size mismatch")
                digest.update(chunk)
                output.write(chunk)
        if total != self.size or digest.hexdigest() != self.digest:
            raise CloudConsentError("local spool fingerprint mismatch")
        return {"sha256": self.digest, "sizeBytes": total}


def verify_source(storage, key, size, version_id, expected_sha256, mime, scanner, extractor):
    """Shared local and remote scanner path; caller supplies a pinned source."""
    from .immediate_publication import MEDIA
    from .upload_outbox_worker import UploadOutboxWorker
    from .neon_object_storage import NeonObjectStorage
    if mime not in MEDIA or not tools_ready(scanner, extractor):
        raise CloudConsentError("media verification unavailable")
    with tempfile.TemporaryDirectory(prefix="mobster-creator-verify-") as scratch:
        source_path = os.path.join(scratch, "media")
        storage.download_to_file(key, source_path)
        with open(source_path, "rb") as data:
            detected = NeonObjectStorage._detect_mime(data.read(8192))
        if detected not in MEDIA or detected != ("audio/mpeg" if mime == "audio/mp3" else mime):
            raise CreatorMediaRejected("media type mismatch")
        os.chmod(source_path, 0o400)
        local = LocalVerifiedObject(source_path, key, expected_sha256, size)
        evidence = UploadOutboxWorker._validate_evidence(
            scanner.scan(storage=local, object_key=key, expected_sha256=expected_sha256),
            expected_sha256)
        if evidence[3] == "malicious":
            raise CreatorMediaRejected("media rejected by scanner")
        if evidence[3] != "clean":
            raise CloudConsentError("media verification incomplete")
        duration = UploadOutboxWorker._validate_metadata_result(
            extractor.extract(storage=local, object_key=key,
                              expected_sha256=expected_sha256, mime_type=detected), expected_sha256)
    return {"versionId": version_id, "sha256": expected_sha256, "scannerEvidence": evidence,
            "durationMs": duration, "detectedMimeType": detected, "publicationState": "not_published"}


def verify_creator_version(transfer, target, version_id, expected_sha256, mime, scanner, extractor):
    storage = PinnedCreatorObject(transfer, target, version_id, expected_sha256)
    return verify_source(storage, target.key, target.size_bytes, version_id,
                         expected_sha256, mime, scanner, extractor)
