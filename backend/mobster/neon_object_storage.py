"""Neon Object Storage adapter for Mobster uploads.

Uses a private S3-compatible bucket and short-lived single-PUT URLs.
The current transfer is restart-only (not multipart/resumable). Completed
objects are read back server-side to verify size and SHA-256.
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

import boto3
from botocore.config import Config


class NeonObjectStorage:
    PROVIDER = "neon_object_storage"
    SINGLE_COPY_LIMIT_BYTES = 5_000_000_000
    COPY_PART_SIZE_BYTES = 64 * 1024 * 1024

    def __init__(self, *, endpoint, region, access_key_id, secret_access_key, bucket, review_only=False):
        values = (endpoint, region, access_key_id, secret_access_key, bucket)
        if not all(isinstance(value, str) and value.strip() for value in values):
            raise ValueError("Neon Object Storage configuration is incomplete")
        self.review_only = bool(review_only)
        if self.review_only:
            parsed=urlsplit(endpoint.strip())
            if (parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password
                    or parsed.query or parsed.fragment):
                raise ValueError("Review storage requires a configured HTTPS origin")
        self.bucket = bucket.strip()
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint.strip(),
            region_name=region.strip(),
            aws_access_key_id=access_key_id.strip(),
            aws_secret_access_key=secret_access_key.strip(),
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=4 if self.review_only else 10,
                read_timeout=8 if self.review_only else 60,
                retries={"total_max_attempts": 1, "mode": "standard"} if self.review_only else {"max_attempts": 3, "mode": "standard"},
            ),
        )

    @classmethod
    def from_environment(cls, *, review_only=False):
        values = [
            os.environ.get("MOBSTER_STORAGE_ENDPOINT", "").strip() or os.environ.get("AWS_ENDPOINT_URL_S3", "").strip() or os.environ.get("FLUXHUB_STORAGE_ENDPOINT", "").strip(),
            os.environ.get("MOBSTER_STORAGE_REGION", "").strip() or os.environ.get("AWS_REGION", "").strip() or os.environ.get("FLUXHUB_STORAGE_REGION", "").strip(),
            os.environ.get("AWS_ACCESS_KEY_ID", "").strip() or os.environ.get("MOBSTER_STORAGE_ACCESS_KEY_ID", "").strip() or os.environ.get("FLUXHUB_STORAGE_ACCESS_KEY_ID", "").strip(),
            os.environ.get("AWS_SECRET_ACCESS_KEY", "").strip() or os.environ.get("MOBSTER_STORAGE_SECRET_ACCESS_KEY", "").strip() or os.environ.get("FLUXHUB_STORAGE_SECRET_ACCESS_KEY", "").strip(),
            os.environ.get("MOBSTER_STORAGE_BUCKET", "").strip() or os.environ.get("FLUXHUB_STORAGE_BUCKET", "").strip(),
        ]
        names = ["MOBSTER_STORAGE_ENDPOINT/AWS_ENDPOINT_URL_S3", "MOBSTER_STORAGE_REGION/AWS_REGION", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "MOBSTER_STORAGE_BUCKET"]
        configured = [bool(value) for value in values]
        if not any(configured):
            return None
        if not all(configured):
            missing = [name for name, value in zip(names, values) if not value]
            raise RuntimeError("Incomplete Mobster storage configuration; missing: " + ", ".join(missing))
        return cls(endpoint=values[0], region=values[1], access_key_id=values[2], secret_access_key=values[3], bucket=values[4], review_only=review_only)

    def _transfer(self, object_key, expires_in=3600, *, expected_size_bytes=None):
        params = {"Bucket": self.bucket, "Key": object_key}
        headers = {}
        if expected_size_bytes is not None:
            if type(expected_size_bytes) is not int or not 1 <= expected_size_bytes <= 5 * 1024**3:
                raise ValueError("invalid signed upload length")
            params["ContentLength"] = expected_size_bytes
            headers["Content-Length"] = str(expected_size_bytes)
        url = self.client.generate_presigned_url(
            "put_object",
            Params=params,
            ExpiresIn=max(60, min(int(expires_in), 3600)),
            HttpMethod="PUT",
        )
        return {
            "provider": self.PROVIDER,
            "method": "PUT",
            "url": url,
            "headers": headers,
            "expiresInSeconds": max(60, min(int(expires_in), 3600)),
        }

    def create_resumable_upload(
        self, upload_id, object_key, expected_size_bytes,
        declared_mime_type, expires_at,
    ):
        # A single presigned PUT is supported up to Neon Object Storage's
        # documented 5 GiB single-object limit. Product uploads have a lower cap.
        if expected_size_bytes > 5 * 1024**3:
            raise ValueError("upload exceeds Neon single-PUT object limit")
        return {
            "provider": self.PROVIDER,
            "storage_upload_id": str(upload_id),
            "object_key": object_key,
            "transfer": self._transfer(object_key, expected_size_bytes=expected_size_bytes),
        }

    def get_upload_instructions(self, upload_id, storage_upload_id, object_key):
        if str(upload_id) != str(storage_upload_id):
            raise ValueError("storage upload identifier mismatch")
        return self._transfer(object_key)

    def get_bounded_upload_instructions(self, upload_id, storage_upload_id, object_key, size_bytes):
        if str(upload_id) != str(storage_upload_id):
            raise ValueError("storage upload identifier mismatch")
        return self._transfer(object_key, expected_size_bytes=int(size_bytes))

    @staticmethod
    def _detect_mime(prefix):
        if prefix.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if prefix.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if prefix.startswith((b"GIF87a", b"GIF89a")):
            return "image/gif"
        if len(prefix) >= 12 and prefix[:4] == b"RIFF" and prefix[8:12] == b"WEBP":
            return "image/webp"
        if prefix.startswith(b"BM"):
            return "image/bmp"
        if prefix.startswith(b"ID3") or prefix[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
            return "audio/mpeg"
        if prefix.startswith(b"fLaC"):
            return "audio/flac"
        if prefix.startswith(b"OggS"):
            # First Ogg identification packet; unknown/video Ogg remains non-audio.
            if len(prefix) > 28:
                start = 27 + prefix[26]
                if prefix[start:].startswith((b"OpusHead", b"\x01vorbis", b"\x7fFLAC", b"Speex   ")):
                    return "audio/ogg"
            return "application/ogg"
        if len(prefix) >= 12 and prefix[:4] in (b"RIFF", b"RF64") and prefix[8:12] == b"WAVE":
            return "audio/wav"
        if len(prefix) >= 12 and prefix[:4] == b"RIFF" and prefix[8:12] == b"AVI ":
            return "video/x-msvideo"
        if prefix.startswith(b"#!AMR-WB\n"):
            return "audio/amr-wb"
        if prefix.startswith(b"#!AMR\n"):
            return "audio/amr"
        if len(prefix) >= 7 and prefix[0] == 0xff and prefix[1] & 0xf6 == 0xf0:
            return "audio/aac"
        if prefix.startswith(b"FLV\x01") and len(prefix) >= 9 and prefix[4] & 1:
            return "video/x-flv"
        if prefix.startswith(b"\x00\x00\x01\xba"):
            return "video/mpeg"
        if len(prefix) > 376 and all(prefix[i] == 0x47 for i in (0, 188, 376)):
            return "video/mp2t"
        if len(prefix) > 388 and all(prefix[i] == 0x47 for i in (4, 196, 388)):
            return "video/mp2t"
        if prefix.startswith(b"\x1aE\xdf\xa3"):
            return "video/x-matroska" if b"matroska" in prefix[:256] else "video/webm"
        if len(prefix) >= 12 and prefix[4:8] == b"ftyp":
            brand = prefix[8:12]
            if brand in (b"M4A ", b"M4B ", b"F4A "):
                return "audio/mp4"
            if brand == b"qt  ":
                return "video/quicktime"
            if brand.startswith(b"3g2"):
                return "video/3gpp2"
            if brand.startswith(b"3gp"):
                return "video/3gpp"
            return "video/mp4"
        if prefix.startswith(b"\x00\x00\x00\x18ftyp"):
            return "video/mp4"
        if prefix.startswith(b"PK\x03\x04"):
            return "application/zip"
        if prefix.startswith(b"%PDF-"):
            return "application/pdf"
        if prefix.startswith(b"\x7fELF"):
            return "application/octet-stream"
        return "application/octet-stream"

    def inspect_completed_upload(self, storage_upload_id, object_key):
        head = self.client.head_object(Bucket=self.bucket, Key=object_key)
        actual_size = int(head.get("ContentLength", -1))
        response = self.client.get_object(Bucket=self.bucket, Key=object_key)
        body = response["Body"]
        digest = hashlib.sha256()
        prefix = bytearray()
        try:
            for chunk in body.iter_chunks(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                digest.update(chunk)
                if len(prefix) < 8192:
                    prefix.extend(chunk[:8192 - len(prefix)])
        finally:
            body.close()
        sha256 = digest.hexdigest()
        detected_mime = self._detect_mime(bytes(prefix))
        modified = head.get("LastModified")
        modified_text = (
            modified.astimezone(timezone.utc).isoformat()
            if isinstance(modified, datetime) else str(modified or "")
        )
        etag = str(head.get("ETag", "")).strip('"')
        return {
            "actual_size_bytes": actual_size,
            "sha256": sha256,
            "detected_mime_type": detected_mime,
            # Neon Object Storage does not currently enforce S3 versioning;
            # content hash + ETag + modification time form a version fingerprint.
            "object_version": "sha256:" + sha256 + ":" + etag + ":" + modified_text,
        }


    def verify_profile_avatar(self, object_key, digest, size, version):
        """Check the exact staged image before private avatar promotion."""
        from io import BytesIO
        from PIL import Image, UnidentifiedImageError
        if type(size) is not int or not 1 <= size <= 45 * 1024:
            return False
        if self.get_object_version(object_key, digest) != version:
            return False
        response = self.client.get_object(Bucket=self.bucket, Key=object_key)
        body = response["Body"]
        try:
            if response.get("ContentLength") != size:
                return False
            # Streaming bodies can legally return a short read without EOF.
            # Continue to the exact bound before comparing the verified hash.
            data = bytearray()
            while len(data) <= size:
                chunk = body.read(min(8192, size + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > size:
                    return False
        finally:
            body.close()
        if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
            return False
        try:
            with Image.open(BytesIO(data), formats=["JPEG"]) as image:
                if image.size != (256, 256) or getattr(image, "n_frames", 1) != 1:
                    return False
                if image.getexif() or any(name not in {"APP0", "APP14"} for name, _ in image.applist):
                    return False
                image.load()
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError):
            return False
        return self.get_object_version(object_key, digest) == version

    def download_to_file(self, object_key, destination, *, chunk_size=1024 * 1024):
        """Stream a private object to a worker-owned file without loading it in RAM."""
        response = self.client.get_object(Bucket=self.bucket, Key=object_key)
        body = response["Body"]
        digest = hashlib.sha256()
        total = 0
        try:
            with open(destination, "wb") as output:
                for chunk in body.iter_chunks(chunk_size=chunk_size):
                    if not chunk:
                        continue
                    output.write(chunk)
                    digest.update(chunk)
                    total += len(chunk)
        finally:
            body.close()
        return {"sha256": digest.hexdigest(), "sizeBytes": total}

    def get_object_version(self, object_key, sha256):
        """Re-check the finalized object identity before issuing a feed URL."""
        head = self.client.head_object(Bucket=self.bucket, Key=object_key)
        modified = head.get("LastModified")
        modified_text = (
            modified.astimezone(timezone.utc).isoformat()
            if isinstance(modified, datetime) else str(modified or "")
        )
        etag = str(head.get("ETag", "")).strip('"')
        return "sha256:" + str(sha256) + ":" + etag + ":" + modified_text

    def promote_object(self, source_key, content_id, sha256, expected_object_version):
        """Copy a finalized staging object to a deterministic, non-client-writable key.

        Legacy outbox jobs wait for PUT expiry. Immediate publication may copy
        earlier: a source ETag condition plus independent hash verification of
        the non-client-writable copy protects against staging changes.
        """
        import uuid
        content_id = str(uuid.UUID(str(content_id)))
        if (not isinstance(source_key, str) or not source_key.startswith(("private/fluxhub/", "private/mobster/"))
                or source_key.startswith("private/fluxhub/immutable/")):
            raise ValueError("upload staging object key is invalid")
        if not isinstance(sha256, str) or len(sha256) != 64:
            raise ValueError("expected SHA-256 is invalid")
        if not isinstance(expected_object_version, str):
            raise ValueError("finalized source object version is required")
        parts = expected_object_version.split(":", 3)
        if len(parts) != 4 or parts[0] != "sha256" or parts[1] != sha256 or not parts[2]:
            raise ValueError("finalized source object version is invalid")
        current = self.get_object_version(source_key, sha256)
        if current != expected_object_version:
            raise ValueError("staging object changed after upload finalization")
        destination_key = (
            "private/fluxhub/immutable/" + content_id + "/" + sha256
        )
        if destination_key != source_key:
            head = self.client.head_object(Bucket=self.bucket, Key=source_key)
            size_bytes = int(head.get("ContentLength", -1))
            if size_bytes < 1 or size_bytes > 5 * 1024**3:
                raise ValueError("staging object size is outside Neon promotion limits")
            copy_source = {"Bucket": self.bucket, "Key": source_key}
            copy_match = '"' + parts[2] + '"'
            if size_bytes <= self.SINGLE_COPY_LIMIT_BYTES:
                self.client.copy_object(
                    Bucket=self.bucket,
                    Key=destination_key,
                    CopySource=copy_source,
                    CopySourceIfMatch=copy_match,
                    MetadataDirective="COPY",
                )
            else:
                created = self.client.create_multipart_upload(
                    Bucket=self.bucket,
                    Key=destination_key,
                    ContentType=head.get("ContentType") or "application/octet-stream",
                    Metadata=head.get("Metadata") or {},
                )
                multipart_id = created["UploadId"]
                copied_parts = []
                try:
                    part_number = 1
                    for start in range(0, size_bytes, self.COPY_PART_SIZE_BYTES):
                        end = min(size_bytes - 1, start + self.COPY_PART_SIZE_BYTES - 1)
                        result = self.client.upload_part_copy(
                            Bucket=self.bucket,
                            Key=destination_key,
                            UploadId=multipart_id,
                            PartNumber=part_number,
                            CopySource=copy_source,
                            CopySourceRange=f"bytes={start}-{end}",
                            CopySourceIfMatch=copy_match,
                        )
                        copied_parts.append({
                            "ETag": result["CopyPartResult"]["ETag"],
                            "PartNumber": part_number,
                        })
                        part_number += 1
                    self.client.complete_multipart_upload(
                        Bucket=self.bucket,
                        Key=destination_key,
                        UploadId=multipart_id,
                        MultipartUpload={"Parts": copied_parts},
                    )
                except Exception:
                    try:
                        self.client.abort_multipart_upload(
                            Bucket=self.bucket, Key=destination_key,
                            UploadId=multipart_id,
                        )
                    except Exception:
                        pass
                    raise
        destination_version = self.get_object_version(destination_key, sha256)
        return destination_key, destination_version

    def delete_expired_post_upload(self, owner, upload, content, digest, version):
        """Called under the lifecycle worker's never-published origin lock."""
        import uuid
        from botocore.exceptions import ClientError

        owner, upload, content = (str(uuid.UUID(str(value))) for value in (owner, upload, content))
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("invalid post digest")
        original = f"private/fluxhub/immutable/{content}/{digest}"
        staging = f"private/mobster/{owner}/{upload}"

        def present(key):
            try:
                observed = self.get_object_version(key, digest)
            except ClientError as error:
                if error.response["Error"]["Code"] in {"404", "NoSuchKey"}:
                    return False
                raise
            if key == original and observed != version:
                raise ValueError("post origin changed")
            return True

        for key in (staging, original):
            if present(key):
                self.client.delete_object(Bucket=self.bucket, Key=key)
                if present(key):
                    raise RuntimeError("post transfer deletion not confirmed")

    def delete_object(self, object_key):
        """Delete a private staging object after its promoted copy is committed."""
        if (not isinstance(object_key, str)
                or not object_key.startswith(("private/fluxhub/", "private/mobster/"))
                or object_key.startswith("private/fluxhub/immutable/")):
            raise ValueError("private upload object key is required")
        self.client.delete_object(Bucket=self.bucket, Key=object_key)

    def put_comment_image(self, object_key, data, mime, digest):
        """Store server-normalized bytes; no client-writable URL for this key."""
        from .comment_image import MAX_BYTES, FORMATS
        if (not object_key.startswith("private/mobster/comment-media/")
                or not object_key.endswith("/" + digest)
                or mime not in FORMATS or not 0 < len(data) <= MAX_BYTES
                or hashlib.sha256(data).hexdigest() != digest):
            raise ValueError("invalid comment image")
        self.client.put_object(Bucket=self.bucket, Key=object_key, Body=data,
                               ContentType=mime, CacheControl="private, no-store")
        observed = self.inspect_completed_upload(None, object_key)
        if (observed["sha256"] != digest or observed["actual_size_bytes"] != len(data)
                or observed["detected_mime_type"] != mime):
            raise ValueError("comment image integrity mismatch")
        return observed["object_version"]

    def create_media_url(self, object_key, mime_type, expires_in=300):
        """Issue a short-lived inline URL for an already-authorized feed asset."""
        lifetime = max(60, min(int(expires_in), 300))
        url = self.client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket,
                "Key": object_key,
                "ResponseContentDisposition": "inline",
                "ResponseContentType": mime_type,
                "ResponseCacheControl": "private, no-store",
            },
            ExpiresIn=lifetime,
            HttpMethod="GET",
        )
        return url, lifetime

    def create_download_url(self, object_key, display_name, mime_type, expires_in=300):
        """Create a short-lived attachment URL for an owner-authorized private object."""
        safe_name = str(display_name or "download").replace("\r", "").replace("\n", "")[:255]
        encoded_name = quote(safe_name, safe="")
        disposition = "attachment; filename=\"download\"; filename*=UTF-8''" + encoded_name
        lifetime = max(60, min(int(expires_in), 900))
        url = self.client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket,
                "Key": object_key,
                "ResponseContentDisposition": disposition,
                "ResponseContentType": "application/octet-stream",
                "ResponseCacheControl": "private, no-store",
            },
            ExpiresIn=lifetime,
            HttpMethod="GET",
        )
        return url, lifetime

    def inventory_page(self, *, limit=100, cursor=None):
        """Bounded, read-only inventory of current objects, not historical versions."""
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("inventory limit must be 1 to 500")
        args = {"Bucket": self.bucket, "MaxKeys": limit}
        if cursor is not None:
            if not isinstance(cursor, str) or not 1 <= len(cursor) <= 4096:
                raise ValueError("invalid inventory cursor")
            args["ContinuationToken"] = cursor
        result = self.client.list_objects_v2(**args)
        objects = [{"key": item["Key"], "sizeBytes": item["Size"]}
                   for item in result.get("Contents", [])]
        next_cursor = result.get("NextContinuationToken") if result.get("IsTruncated") else None
        if result.get("IsTruncated") and (not next_cursor or next_cursor == cursor):
            raise RuntimeError("inventory pagination did not advance")
        return {"items": objects, "nextCursor": next_cursor}

    def abort_upload(self, storage_upload_id, object_key):
        """Confirm removal of the known staging key before releasing quota."""
        from botocore.exceptions import ClientError
        self.client.delete_object(Bucket=self.bucket, Key=object_key)
        try:
            self.client.head_object(Bucket=self.bucket, Key=object_key)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return
            raise
        raise RuntimeError("staging deletion not confirmed")
