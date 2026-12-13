import unittest
from unittest.mock import Mock

from mobster.creator_catalogue_delivery import CreatorCatalogueDelivery, version_media_url
from mobster.creator_multipart import CreatorMultipartTransfer, MultipartTarget
from mobster.creator_multipart_api import dispatch


class CreatorPublicationTests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"
    CONNECTION = "00000000-0000-0000-0000-000000000002"
    UPLOAD = "00000000-0000-0000-0000-000000000003"

    def setUp(self):
        self.client = Mock()
        self.transfer = CreatorMultipartTransfer(self.client,owner=self.OWNER,
            connection_id=self.CONNECTION,provider="backblaze_b2",bucket="mobster-test")
        self.target = MultipartTarget(self.OWNER,self.CONNECTION,self.UPLOAD,
            "backblaze_b2","mobster-test","remote-id",3,16*1024**2)
        self.client.head_object.return_value = {"VersionId":"v1","ContentLength":3}
        self.client.generate_presigned_url.return_value = "https://s3.us-west-002.backblazeb2.com/object"

    def test_grant_pins_exact_version(self):
        self.assertIsNotNone(version_media_url(self.transfer,self.target,"v1","video/mp4",900))
        args = self.client.generate_presigned_url.call_args.kwargs
        self.assertEqual(args["Params"]["VersionId"],"v1")
        self.assertEqual(args["ExpiresIn"],300)

    def test_changed_or_missing_version_never_granted(self):
        self.client.head_object.return_value = {"VersionId":"v2","ContentLength":3}
        self.assertIsNone(version_media_url(self.transfer,self.target,"v1","video/mp4",300))
        self.assertIsNone(version_media_url(self.transfer,self.target,"null","video/mp4",300))
        self.client.generate_presigned_url.assert_not_called()

    def test_wrong_size_never_granted(self):
        self.client.head_object.return_value = {"VersionId":"v1","ContentLength":4}
        self.assertIsNone(version_media_url(self.transfer,self.target,"v1","video/mp4",300))
        self.client.generate_presigned_url.assert_not_called()

    def test_untrusted_url_rejected(self):
        self.client.generate_presigned_url.return_value = "https://s3.us-west-002.backblazeb2.com.example.org/object"
        self.assertIsNone(version_media_url(self.transfer,self.target,"v1","video/mp4",300))

    def test_publish_route_requires_matching_backend_delivery(self):
        api = Mock()
        api._account_id.return_value = self.OWNER
        api._read_json.return_value = {"title":"Test","sha256":"a"*64,"attested":True}
        api._problem.side_effect = lambda rid,status,code,title: {"code":code}
        api._response.side_effect = lambda start,status,body: (status,body)
        api.creator_publication_service.multipart = api.creator_multipart_service
        env = {"PATH_INFO":"/me/storage/uploads/"+self.UPLOAD+"/publish","REQUEST_METHOD":"POST"}
        status,_ = dispatch(api,env,Mock(),"request")
        self.assertEqual(status,"503 Service Unavailable")
        api.creator_publication_service.publish.assert_not_called()
        api.media_delivery = CreatorCatalogueDelivery(None,api.creator_multipart_service)
        status,_ = dispatch(api,env,Mock(),"request")
        self.assertEqual(status,"200 OK")
        api.creator_publication_service.publish.assert_called_once_with(
            self.OWNER,self.UPLOAD,api._read_json.return_value)
