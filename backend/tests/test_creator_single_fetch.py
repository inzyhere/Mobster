import hashlib
import tempfile
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

from mobster.creator_version_verification import LocalVerifiedObject, verify_creator_version
from mobster.creator_cloud_onboarding import CloudConsentError
from mobster.creator_multipart import MultipartTarget, CreatorMultipartTransfer


class CreatorSingleFetchTests(unittest.TestCase):
    def test_scan_and_metadata_share_one_provider_read(self):
        payload = b"ID3" + b"test audio"
        digest = hashlib.sha256(payload).hexdigest()
        owner = "00000000-0000-0000-0000-000000000001"
        connection = "00000000-0000-0000-0000-000000000002"
        upload = "00000000-0000-0000-0000-000000000003"
        target = MultipartTarget(owner, connection, upload, "backblaze_b2",
                                 "mobster-test", "remote", len(payload), 16*1024**2)
        client = Mock()
        transfer = CreatorMultipartTransfer(client, owner=owner, connection_id=connection,
                                           provider=target.provider, bucket=target.bucket)
        body = Mock()
        body.iter_chunks.return_value = [payload]
        client.get_object.return_value = {"Body":body,"VersionId":"v1","ContentLength":len(payload)}
        scanner, extractor = Mock(), Mock()
        sources = []
        def inspect(storage, object_key, expected_sha256, **kwargs):
            sources.append(storage.source_path)
            with tempfile.NamedTemporaryFile() as output:
                self.assertEqual(storage.download_to_file(object_key,output.name)["sha256"],digest)
                self.assertEqual(Path(output.name).read_bytes(),payload)
            return {"sha256":digest,"scannerName":"test","scannerVersion":"1",
                    "verdict":"clean","findings":{},"durationMs":1000}
        scanner.scan.side_effect = inspect
        extractor.extract.side_effect = inspect
        with patch("mobster.creator_version_verification.tools_ready",return_value=True):
            result = verify_creator_version(transfer,target,"v1",digest,"audio/mpeg",scanner,extractor)
        self.assertEqual(result["durationMs"],1000)
        client.get_object.assert_called_once_with(Bucket=target.bucket,Key=target.key,VersionId="v1")
        body.close.assert_called_once()
        self.assertEqual(sources[0],sources[1])
        self.assertFalse(Path(sources[0]).exists())

    def test_spool_changed_bytes_fail_closed(self):
        with tempfile.TemporaryDirectory() as scratch:
            source = Path(scratch)/"source"
            source.write_bytes(b"bad")
            local = LocalVerifiedObject(source,"key",hashlib.sha256(b"abc").hexdigest(),3)
            with self.assertRaises(CloudConsentError):
                local.download_to_file("key",Path(scratch)/"copy")
            with self.assertRaises(CloudConsentError):
                local.download_to_file("other",Path(scratch)/"copy")
