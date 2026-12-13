import hashlib
import unittest
from unittest.mock import Mock
from mobster.direct_publication import direct_storage_ready, promote_direct, inspect_creator_direct
from mobster.creator_multipart import MultipartTarget, CreatorMultipartTransfer
from mobster.creator_cloud_onboarding import CloudConsentError
from mobster.upload_service import UploadStorageUnavailable

class DirectPublicationTests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"
    CONNECTION = "00000000-0000-0000-0000-000000000002"
    UPLOAD = "00000000-0000-0000-0000-000000000003"

    def test_platform_promotion_only_requires_storage(self):
        storage=Mock()
        digest="a"*64
        key="private/fluxhub/immutable/"+self.UPLOAD+"/"+digest
        version="sha256:"+digest+":etag:stamp"
        storage.promote_object.return_value=(key,version)
        storage.get_object_version.return_value=version
        storage.inspect_completed_upload.return_value={"sha256":digest,"actual_size_bytes":100,
            "detected_mime_type":"image/png","object_version":version}
        self.assertTrue(direct_storage_ready(storage))
        self.assertEqual(promote_direct(storage,"private/mobster/staging",self.UPLOAD,digest,
            version,"image/png",100),(key,version))
        storage.inspect_completed_upload.return_value["sha256"]="b"*64
        with self.assertRaises(ValueError):
            promote_direct(storage,"private/mobster/staging",self.UPLOAD,digest,version,"image/png",100)

    def test_missing_storage_unavailable(self):
        with self.assertRaises(UploadStorageUnavailable):
            direct_storage_ready(None)

    def test_creator_media_direct_without_scanner(self):
        for mime,payload in (("audio/mpeg",b"ID3sample"),("image/png",b"\x89PNG\r\n\x1a\n"),
                             ("video/mp4",b"\x00\x00\x00\x18ftypisom")):
            with self.subTest(mime=mime):
                client=Mock()
                target=MultipartTarget(self.OWNER,self.CONNECTION,self.UPLOAD,"backblaze_b2",
                    "mobster-test","remote",len(payload),16*1024**2)
                transfer=CreatorMultipartTransfer(client,owner=self.OWNER,connection_id=self.CONNECTION,
                    provider=target.provider,bucket=target.bucket)
                body=Mock()
                body.iter_chunks.return_value=[payload]
                client.get_object.return_value={"Body":body,"VersionId":"v1","ContentLength":len(payload)}
                self.assertEqual(inspect_creator_direct(transfer,target,"v1",hashlib.sha256(payload).hexdigest(),mime),mime)
                client.get_object.assert_called_once_with(Bucket=target.bucket,Key=target.key,VersionId="v1")
                body.close.assert_called_once()
                with self.assertRaises(CloudConsentError):
                    inspect_creator_direct(transfer,target,"v1","f"*64,mime)
