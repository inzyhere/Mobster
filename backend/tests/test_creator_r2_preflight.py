import unittest
from unittest.mock import Mock
from mobster.creator_r2_preflight import creator_bucket_name, inspect_r2_access
from mobster.creator_cloud_onboarding import CloudConsentError


class CreatorR2PreflightTests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"
    OTHER = "00000000-0000-0000-0000-000000000002"
    CONNECTION = "00000000-0000-0000-0000-000000000003"
    SUBJECT = "a" * 32

    def probe(self, get, **overrides):
        args = dict(owner=self.OWNER, connection_id=self.CONNECTION,
                    provider_subject=self.SUBJECT, credentials={
                        "access_token": "test-token", "expires_at": 1000},
                    now=10, http_get=get)
        args.update(overrides)
        return inspect_r2_access(**args)

    def test_bucket_is_stable_and_account_specific(self):
        name = creator_bucket_name(self.OWNER, self.CONNECTION)
        self.assertRegex(name, r"^mobster-[a-f0-9]{40}$")
        self.assertEqual(name, creator_bucket_name(self.OWNER, self.CONNECTION))
        self.assertNotEqual(name, creator_bucket_name(self.OTHER, self.CONNECTION))

    def test_expired_token_never_calls_provider(self):
        get = Mock()
        result = self.probe(get, credentials={"access_token":"test", "expires_at":30})
        self.assertEqual(result["state"], "reauthorization_required")
        self.assertFalse(result["publicUploadAvailable"])
        get.assert_not_called()

    def test_injected_account_never_calls_provider(self):
        get = Mock()
        with self.assertRaises(CloudConsentError):
            self.probe(get, provider_subject="../other")
        get.assert_not_called()

    def test_absent_bucket_does_not_provision(self):
        get = Mock()
        get.return_value.status_code = 404
        result = self.probe(get)
        self.assertEqual(result["state"], "spending_control_required")
        self.assertEqual(result["effectiveUploadLimitBytes"], 0)
        self.assertIsNone(result["availableBytes"])
        self.assertEqual(get.call_count, 1)
        self.assertFalse(get.call_args.kwargs["allow_redirects"])

    def test_existing_bucket_is_not_adopted(self):
        get = Mock()
        get.return_value.status_code = 200
        name = creator_bucket_name(self.OWNER, self.CONNECTION)
        get.return_value.json.return_value = {"success":True,"result":{"name":name}}
        result = self.probe(get)
        self.assertEqual(result["state"], "bucket_ownership_unverified")
        self.assertFalse(result["bucketConfigured"])
        self.assertNotIn(name, str(result))

    def test_forbidden_and_bad_response_fail_closed(self):
        get = Mock()
        for status in (401,403,429,500,302):
            get.return_value.status_code = status
            self.assertFalse(self.probe(get)["publicUploadAvailable"])
        get.return_value.status_code = 200
        get.return_value.json.return_value = {"success":True,"result":{"name":"other"}}
        self.assertEqual(self.probe(get)["state"], "r2_unavailable")
