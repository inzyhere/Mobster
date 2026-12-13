"""Read and verify an exact completed creator object version.

Never resolve a mutable latest object or expose a presigned read URL. This is
a verification primitive, not a publication or catalogue integration.
"""
import hashlib
import re

from .creator_cloud_onboarding import CloudConsentError
from .upload_policy import processing_limit


class PinnedCreatorObject:
    def __init__(self, transfer, target, version_id, expected_sha256):
        transfer._check(target)
        if (not isinstance(version_id,str) or not 1 <= len(version_id) <= 1024
                or version_id == "null" or any(ord(c)<33 or ord(c)>126 for c in version_id)):
            raise CloudConsentError("exact object version unavailable")
        if not isinstance(expected_sha256,str) or not re.fullmatch(r"[0-9a-f]{64}",expected_sha256):
            raise CloudConsentError("invalid media fingerprint")
        if target.size_bytes > processing_limit():
            raise CloudConsentError("media exceeds configured upload limit")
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
