import unittest
from unittest.mock import Mock, patch
from mobster.immediate_publication import verify_immutable, immediate_tools
from mobster.upload_service import UploadStorageUnavailable

class ImmediatePublicationTests(unittest.TestCase):
    def setUp(self):
        self.storage = Mock()
        self.digest = "a" * 64
        self.content = "00000000-0000-0000-0000-000000000001"
        self.key = "private/fluxhub/immutable/" + self.content + "/" + self.digest
        self.version = "sha256:" + self.digest + ":etag:stamp"
        self.storage.promote_object.return_value = (self.key, self.version)
        self.storage.get_object_version.return_value = self.version
        self.scanner = Mock()
        self.scanner.scan.return_value = dict(sha256=self.digest, scannerName="test",
            scannerVersion="1", verdict="clean", findings={})
        self.extractor = Mock()
        self.extractor.extract.return_value = dict(sha256=self.digest, durationMs=1000)

    def verify(self):
        return verify_immutable(self.storage, (self.scanner, self.extractor),
            "private/mobster/staging", self.content, self.digest, self.version, "video/mp4")

    def test_clean_bound_bytes(self):
        key, version, evidence, duration = self.verify()
        self.assertEqual((key, version, duration), (self.key, self.version, 1000))
        self.assertEqual(evidence[3], "clean")
        self.storage.delete_object.assert_not_called()

    def test_malicious_rejected(self):
        self.scanner.scan.return_value["verdict"] = "malicious"
        with self.assertRaises(ValueError): self.verify()
        self.extractor.extract.assert_not_called()
        self.storage.delete_object.assert_called_once_with(self.key)

    def test_mismatched_bytes_rejected(self):
        self.scanner.scan.return_value["sha256"] = "b" * 64
        with self.assertRaises(RuntimeError): self.verify()
        self.storage.delete_object.assert_called_once_with(self.key)

    def test_disabled_preflight(self):
        with patch.dict("os.environ", {"MOBSTER_IMMEDIATE_PUBLICATION": "false"}):
            with self.assertRaises(UploadStorageUnavailable): immediate_tools(self.storage)

    def test_unavailable_after_transfer_does_not_promote(self):
        with self.assertRaises(UploadStorageUnavailable):
            verify_immutable(self.storage, (None, None), "private/staging",
                             self.content, self.digest, self.version, "video/mp4")
        self.storage.promote_object.assert_not_called()
