import unittest
from unittest.mock import Mock, patch

from mobster.creator_b2_onboarding import authorize_b2, creator_prefix, b2_readiness, B2ConnectionError
from mobster.creator_cloud_onboarding import CloudConsentError
from mobster.creator_cloud_api import connect_backblaze


class CreatorB2Tests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"

    def setUp(self):
        self.get = Mock()
        self.get.return_value.status_code = 200
        self.allowed = {"buckets":[{"id":"abc123","name":"mobster-test"}],
            "capabilities":["listBuckets","listFiles","readFiles","writeFiles","deleteFiles"],
            "namePrefix":creator_prefix(self.OWNER)}
        self.storage = {"allowed":self.allowed,
            "s3ApiUrl":"https://s3.us-west-002.backblazeb2.com",
            "apiUrl":"https://api001.backblazeb2.com"}
        self.get.return_value.json.return_value = {"accountId":"abc123",
            "apiInfo":{"storageApi":self.storage},"authorizationToken":"token"}
        self.post = Mock()
        self.post.return_value.status_code = 200
        self.bucket = {"accountId":"abc123","bucketId":"abc123","bucketName":"mobster-test","bucketType":"allPrivate"}
        self.post.return_value.json.return_value = {"buckets":[self.bucket]}

    def authorize(self, **kwargs):
        return authorize_b2(self.OWNER,key_id="key123",application_key="secret123",http_get=self.get,http_post=self.post,**kwargs)

    def test_scoped_key(self):
        result = self.authorize()
        self.assertEqual(result.region,"us-west-002")
        self.assertEqual(result.prefix,creator_prefix(self.OWNER))
        self.assertNotIn("secret123",repr(result))
        self.assertFalse(self.get.call_args.kwargs["allow_redirects"])
        self.assertFalse(self.post.call_args.kwargs["allow_redirects"])
        self.assertEqual(self.post.call_args.kwargs["json"],{"accountId":"abc123","bucketId":"abc123"})

    def test_console_read_only_key_with_listing_and_metadata_is_accepted(self):
        self.allowed["capabilities"] = ["listBuckets","listFiles","readFiles","listAllBucketNames",
            "readBuckets","readBucketEncryption","readBucketRetentions","readFileLegalHolds","readFileRetentions"]
        result = self.authorize(require_write=False)
        self.assertIn("listAllBucketNames", result.capabilities)
        self.assertNotIn("writeFiles", result.capabilities)
        with self.assertRaises(B2ConnectionError):
            self.authorize()  # transfer resolver still requires writes and deletes
        self.assertFalse(b2_readiness()["publicUploadAvailable"])

    def test_specific_reason_codes_without_provider_secret(self):
        self.allowed["namePrefix"] = "wrong/"
        with self.assertRaises(B2ConnectionError) as failed:
            self.authorize()
        self.assertEqual(failed.exception.code, "b2_prefix_scope")
        self.allowed["namePrefix"] = creator_prefix(self.OWNER)
        self.post.return_value.status_code = 401
        with self.assertRaises(B2ConnectionError) as failed:
            self.authorize()
        self.assertEqual(failed.exception.code, "b2_bucket_listing")
        self.get.return_value.status_code = 401
        with self.assertRaises(B2ConnectionError) as failed:
            self.authorize()
        self.assertEqual(failed.exception.code, "b2_key_rejected")
        self.assertNotIn("secret123", str(failed.exception))

    def test_master_or_broad_key_rejected(self):
        for buckets in (None, [], self.allowed["buckets"]*2):
            with self.subTest(buckets=buckets):
                self.allowed["buckets"]=buckets
                with self.assertRaises(CloudConsentError): self.authorize()

    def test_excessive_permissions_rejected(self):
        self.allowed["capabilities"].append("writeKeys")
        with self.assertRaises(CloudConsentError): self.authorize()

    def test_wrong_prefix_rejected(self):
        self.allowed["namePrefix"]="other/"
        with self.assertRaises(CloudConsentError): self.authorize()

    def test_arbitrary_endpoint_rejected(self):
        self.storage["s3ApiUrl"]="https://s3.us-west-002.backblazeb2.com.example.com"
        with self.assertRaises(CloudConsentError): self.authorize()

    def test_success_does_not_claim_free_account(self):
        self.authorize()
        self.assertFalse(b2_readiness()["publicUploadAvailable"])
        self.assertIsNone(b2_readiness()["availableBytes"])

    def test_connect_does_not_return_secret(self):
        store=Mock()
        store.save_authorization.return_value="connection"
        verified=self.authorize()
        with patch("mobster.creator_b2_onboarding.authorize_b2",return_value=verified):
            result=connect_backblaze(store,self.OWNER,{"keyId":"key123","applicationKey":"secret123"})
        args=store.save_authorization.call_args.args
        self.assertEqual(args[:3],(self.OWNER,"backblaze_b2","abc123"))
        self.assertEqual(args[3]["application_key"],"secret123")
        self.assertNotIn("secret123",repr(result))
        self.assertFalse(result["publicUploadAvailable"])

    def test_public_or_unverifiable_bucket_rejected(self):
        for kind in ("allPublic","restricted",None):
            self.bucket["bucketType"] = kind
            with self.assertRaises(CloudConsentError):
                self.authorize()
        self.bucket["bucketType"] = "allPrivate"
        self.post.return_value.status_code = 403
        with self.assertRaises(CloudConsentError):
            self.authorize()

    def test_bucket_identity_mismatch_rejected(self):
        self.bucket["bucketId"] = "different"
        with self.assertRaises(CloudConsentError):
            self.authorize()

    def test_untrusted_native_api_host_never_contacted(self):
        self.storage["apiUrl"] = "https://api001.backblazeb2.com.example.org"
        with self.assertRaises(CloudConsentError):
            self.authorize()
        self.post.assert_not_called()
