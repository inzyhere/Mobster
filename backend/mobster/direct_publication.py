"""Direct public media publication: no malware or metadata scanner dependency.

Integrity, format admission and object identity are transport checks, not a
malware verdict. Never create a clean scan receipt for this path.
"""
import hashlib
from .public_media_policy import MEDIA
from .upload_service import UploadStorageUnavailable


def direct_storage_ready(storage):
    if not all(callable(getattr(storage, name, None)) for name in
               ("promote_object", "get_object_version", "inspect_completed_upload")):
        raise UploadStorageUnavailable("Public upload storage unavailable")
    return True


def promote_direct(storage, source, content_id, digest, version, mime, size):
    direct_storage_ready(storage)
    key = "private/fluxhub/immutable/" + content_id + "/" + digest
    promoted, observed = storage.promote_object(source, content_id, digest, version)
    if promoted != key or not observed.startswith("sha256:" + digest + ":"):
        raise ValueError("immutable origin unavailable")
    copied = storage.inspect_completed_upload(storage_upload_id=None, object_key=key)
    if (copied.get("sha256") != digest or copied.get("actual_size_bytes") != size
            or copied.get("detected_mime_type") != mime
            or copied.get("object_version") != observed
            or storage.get_object_version(key, digest) != observed):
        raise ValueError("immutable origin changed")
    return key, observed


def inspect_creator_direct(transfer, target, version, digest, mime):
    from .neon_object_storage import NeonObjectStorage
    from .creator_cloud_onboarding import CloudConsentError
    transfer._check(target)
    if mime not in MEDIA or not isinstance(version,str) or not version or version=="null":
        raise CloudConsentError("unsupported media or version")
    response = transfer.client.get_object(Bucket=target.bucket, Key=target.key, VersionId=version)
    body = response["Body"]
    observed = hashlib.sha256()
    count = 0
    prefix = bytearray()
    try:
        if response.get("VersionId") != version or response.get("ContentLength") != target.size_bytes:
            raise CloudConsentError("object identity mismatch")
        for chunk in body.iter_chunks(chunk_size=1024**2):
            count += len(chunk)
            if count > target.size_bytes:
                raise CloudConsentError("object size mismatch")
            observed.update(chunk)
            if len(prefix)<8192:
                prefix.extend(chunk[:8192-len(prefix)])
        detected = NeonObjectStorage._detect_mime(bytes(prefix))
        if count != target.size_bytes or observed.hexdigest()!=digest:
            raise CloudConsentError("object integrity mismatch")
        if detected not in MEDIA or detected != ("audio/mpeg" if mime=="audio/mp3" else mime):
            raise CloudConsentError("unsupported media format")
        return detected
    finally:
        body.close()


def video_metadata(value):
    """Client presentation hints only. Never used as authorization or scan evidence."""
    if value is None:
        return 0, False
    if not isinstance(value, dict) or set(value) != {"durationMs", "width", "height"}:
        raise ValueError("invalid video metadata")
    duration, width, height = (value[k] for k in ("durationMs", "width", "height"))
    if (any(type(n) is not int for n in (duration, width, height)) or
            not (0 < duration <= 604800000 and 0 < width <= 16384 and 0 < height <= 16384)):
        raise ValueError("invalid video dimensions or duration")
    return duration, duration <= 180000 and height > width
