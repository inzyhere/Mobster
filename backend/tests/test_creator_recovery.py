import hashlib
import tempfile
import unittest
from unittest.mock import Mock

from botocore.exceptions import ClientError
from mobster.creator_cloud_onboarding import CloudConsentError
from mobster.creator_multipart import MultipartTarget, CreatorMultipartTransfer
from mobster.creator_multipart_cleanup import confirm_abandoned
from mobster.creator_version_verification import PinnedCreatorObject


class CreatorRecoveryTests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"
    CONNECTION = "00000000-0000-0000-0000-000000000002"
    UPLOAD = "00000000-0000-0000-0000-000000000003"

    def setUp(self):
        self.client = Mock()
        self.transfer = CreatorMultipartTransfer(self.client,owner=self.OWNER,
            connection_id=self.CONNECTION,provider="backblaze_b2",bucket="mobster-test")
        self.target = MultipartTarget(self.OWNER,self.CONNECTION,self.UPLOAD,
            "backblaze_b2","mobster-test","remote-id",3,16*1024**2)

    def absent(self):
        self.client.list_parts.side_effect = ClientError({"Error":{"Code":"NoSuchUpload"}},"ListParts")
        self.client.list_multipart_uploads.return_value = {"IsTruncated":False}
        self.client.list_object_versions.return_value = {"IsTruncated":False}

    def test_abandoned_requires_exact_provider_absence(self):
        self.absent()
        self.assertTrue(confirm_abandoned(self.transfer,self.target))
        self.client.list_object_versions.assert_called_once_with(
            Bucket=self.target.bucket,Prefix=self.target.key,MaxKeys=100)

    def test_existing_version_or_pending_upload_retains_reservation(self):
        self.absent()
        self.client.list_object_versions.return_value = {"IsTruncated":False,
            "Versions":[{"Key":self.target.key,"VersionId":"version"}]}
        self.assertFalse(confirm_abandoned(self.transfer,self.target))
        self.client.list_multipart_uploads.return_value = {"IsTruncated":False,
            "Uploads":[{"Key":self.target.key,"UploadId":"another"}]}
        self.assertFalse(confirm_abandoned(self.transfer,self.target))

    def test_truncated_listing_or_access_denial_not_absence(self):
        self.absent()
        self.client.list_multipart_uploads.return_value = {"IsTruncated":True}
        self.assertFalse(confirm_abandoned(self.transfer,self.target))
        self.client.list_parts.side_effect = ClientError({"Error":{"Code":"AccessDenied"}},"ListParts")
        with self.assertRaises(ClientError):
            confirm_abandoned(self.transfer,self.target)

    def pinned(self):
        return PinnedCreatorObject(self.transfer,self.target,"version",
                                   hashlib.sha256(b"abc").hexdigest())

    def test_reads_exact_version_and_hash(self):
        body=Mock()
        body.iter_chunks.return_value=[b"a",b"bc"]
        self.client.get_object.return_value={"Body":body,"VersionId":"version","ContentLength":3}
        with tempfile.NamedTemporaryFile() as output:
            result=self.pinned().download_to_file(self.target.key,output.name)
            self.assertEqual(result["sizeBytes"],3)
        self.client.get_object.assert_called_once_with(
            Bucket=self.target.bucket,Key=self.target.key,VersionId="version")
        body.close.assert_called_once()

    def test_wrong_version_or_digest_rejected(self):
        body=Mock()
        body.iter_chunks.return_value=[b"bad"]
        with tempfile.NamedTemporaryFile() as output:
            for version in ("other","version"):
                self.client.get_object.return_value={"Body":body,"VersionId":version,"ContentLength":3}
                with self.assertRaises(CloudConsentError):
                    self.pinned().download_to_file(self.target.key,output.name)

    def test_missing_version_rejected_without_provider_call(self):
        with self.assertRaises(CloudConsentError):
            PinnedCreatorObject(self.transfer,self.target,"null",hashlib.sha256(b"abc").hexdigest())
        self.client.get_object.assert_not_called()
