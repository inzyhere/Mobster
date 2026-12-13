"""Provider-neutral S3 multipart transfer primitives for creator-owned storage.

Internal only: callers must persist an owner-bound session, reserve quota and
verify spending controls before initiating transfers. No upload route uses
this module yet. No implicit fallback to a different provider or bucket.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .creator_cloud_onboarding import CloudConsentError, _owner

MIB = 1024**2
MAX_PARTS = 10000
MAX_SIZE = 5 * 1024**4
_ETAG = re.compile(r'^[\x21\x23-\x7e]{1,128}$')


@dataclass(frozen=True)
class MultipartTarget:
    owner: str
    connection_id: str
    upload_id: str
    provider: str
    bucket: str
    provider_upload_id: str = field(repr=False)
    size_bytes: int
    part_size: int

    def __post_init__(self):
        for name in ("owner", "connection_id", "upload_id"):
            object.__setattr__(self, name, _owner(getattr(self, name)))
        if self.provider not in {"backblaze_b2", "cloudflare_r2"}:
            raise CloudConsentError("unsupported multipart provider")
        if not isinstance(self.bucket, str) or not re.fullmatch(r"[a-zA-Z0-9-]{3,63}", self.bucket):
            raise CloudConsentError("invalid storage bucket")
        if (not isinstance(self.provider_upload_id, str) or not 1 <= len(self.provider_upload_id) <= 2048
                or type(self.size_bytes) is not int or not 1 <= self.size_bytes <= MAX_SIZE
                or type(self.part_size) is not int or not 5*MIB <= self.part_size <= 5*1024**3
                or self.part_count > MAX_PARTS):
            raise CloudConsentError("invalid multipart target")

    @property
    def key(self):
        return "mobster/" + self.owner + "/staging/" + self.upload_id

    @property
    def part_count(self):
        return (self.size_bytes + self.part_size - 1) // self.part_size

    def part_length(self, number):
        if type(number) is not int or not 1 <= number <= self.part_count:
            raise CloudConsentError("invalid part number")
        return min(self.part_size, self.size_bytes - (number-1)*self.part_size)


def choose_part_size(size_bytes):
    if type(size_bytes) is not int or not 1 <= size_bytes <= MAX_SIZE:
        raise CloudConsentError("unsupported upload size")
    return max(16*MIB, ((size_bytes + MAX_PARTS*MIB - 1)//(MAX_PARTS*MIB))*MIB)


class CreatorMultipartTransfer:
    """Uses an injected, verified provider-specific S3 client.

    Never accepts arbitrary endpoints or credentials from Android. Part URLs
    are restricted to the recorded bucket/key/upload ID and exact byte count.
    """
    def __init__(self, client, *, owner, connection_id, provider, bucket):
        self.client = client
        self.owner, self.connection_id = _owner(owner), _owner(connection_id)
        self.provider, self.bucket = provider, bucket

    def _check(self, target):
        if (not isinstance(target, MultipartTarget)
                or (target.owner, target.connection_id, target.provider, target.bucket)
                != (self.owner, self.connection_id, self.provider, self.bucket)):
            raise CloudConsentError("multipart session unavailable")

    def initiate(self, upload_id, size_bytes, mime_type, *, reserved_limit_bytes,
                 spending_control_verified):
        if (spending_control_verified is not True or type(reserved_limit_bytes) is not int
                or type(size_bytes) is not int or not 1 <= size_bytes <= reserved_limit_bytes):
            raise CloudConsentError("upload capacity not authorized")
        part_size = choose_part_size(size_bytes)
        # Validate all metadata before any provider mutation.
        target = MultipartTarget(self.owner, self.connection_id, upload_id,
            self.provider, self.bucket, "pending", size_bytes, part_size)
        if not isinstance(mime_type, str) or not re.fullmatch(r"[A-Za-z0-9.+_-]+/[A-Za-z0-9.+_-]+", mime_type):
            raise CloudConsentError("invalid content type")
        response = self.client.create_multipart_upload(Bucket=target.bucket,
            Key=target.key, ContentType=mime_type)
        return MultipartTarget(target.owner, target.connection_id, target.upload_id,
            target.provider, target.bucket, response["UploadId"], size_bytes, part_size)

    def part_grant(self, target, number, *, expires_at, now=None):
        self._check(target)
        length = target.part_length(number)
        now = now or datetime.now(timezone.utc)
        if not isinstance(expires_at, datetime) or expires_at.tzinfo is None:
            raise CloudConsentError("invalid upload expiry")
        seconds = min(300, int((expires_at-now).total_seconds()))
        if seconds < 1:
            raise CloudConsentError("upload session expired")
        url = self.client.generate_presigned_url("upload_part", Params={
            "Bucket":target.bucket, "Key":target.key,
            "UploadId":target.provider_upload_id, "PartNumber":number,
            "ContentLength":length}, ExpiresIn=seconds, HttpMethod="PUT")
        return {"method":"PUT", "url":url, "partNumber":number,
                "offset":(number-1)*target.part_size, "sizeBytes":length,
                "headers":{"Content-Length":str(length)}, "expiresInSeconds":seconds}

    def uploaded_parts(self, target):
        """Resume from provider observations, never from client claims."""
        self._check(target)
        parts = {}
        marker = 0
        for _ in range(MAX_PARTS):
            result = self.client.list_parts(Bucket=target.bucket, Key=target.key,
                UploadId=target.provider_upload_id, PartNumberMarker=marker)
            for row in result.get("Parts", []):
                number, size, etag = row["PartNumber"], row["Size"], row["ETag"]
                if (number in parts or type(size) is not int or size != target.part_length(number)
                        or not isinstance(etag, str) or not _ETAG.fullmatch(etag.strip('"'))):
                    raise CloudConsentError("invalid provider part metadata")
                parts[number] = {"PartNumber":number,"ETag":etag}
            if not result.get("IsTruncated"):
                return [parts[n] for n in sorted(parts)]
            next_marker = int(result["NextPartNumberMarker"])
            if next_marker <= marker or next_marker > target.part_count:
                raise CloudConsentError("invalid provider pagination")
            marker = next_marker
        raise CloudConsentError("provider pagination limit exceeded")

    def complete(self, target):
        self._check(target)
        parts = self.uploaded_parts(target)
        if [p["PartNumber"] for p in parts] != list(range(1,target.part_count+1)):
            raise CloudConsentError("upload is incomplete")
        # Completion is not publication. Exact-version inspection and scanning
        # are mandatory in the caller before indexing this content.
        return self.client.complete_multipart_upload(Bucket=target.bucket,
            Key=target.key, UploadId=target.provider_upload_id,
            MultipartUpload={"Parts":parts})

    def abort(self, target):
        self._check(target)
        self.client.abort_multipart_upload(Bucket=target.bucket,
            Key=target.key, UploadId=target.provider_upload_id)
