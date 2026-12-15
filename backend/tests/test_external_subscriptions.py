import unittest
from unittest.mock import MagicMock
from backend.mobster.external_creator_identity import creator_key,validate_key,is_followed
from backend.mobster.external_subscriptions import change_subscription,list_subscriptions

OWNER="10000000-0000-4000-8000-000000000001"
class ExternalSubscriptionTests(unittest.TestCase):
    def test_provider_namespace_and_case_preserved(self):
        self.assertEqual(creator_key("Instagram","Example"),"instagram:Example")
        self.assertNotEqual(creator_key("Instagram","Example"),creator_key("Instagram","example"))
        self.assertNotEqual(creator_key("Instagram","Example"),creator_key("X","Example"))
        self.assertIsNone(creator_key("YouTube","display name"))
        self.assertIsNone(creator_key("PeerTube","123"))
    def test_peertube_federation(self):
        self.assertNotEqual(creator_key("PeerTube","1","https://a.example/accounts/name"),
                            creator_key("PeerTube","1","https://b.example/accounts/name"))
    def test_native_owner_scope_and_idempotency(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        self.assertTrue(change_subscription(db,OWNER,{"key":"x:creator","name":"Creator","following":True})["following"])
        self.assertIn("ON CONFLICT",cur.execute.call_args.args[0])
        self.assertEqual(cur.execute.call_args.args[1],(OWNER,"x:creator","Creator"))
        change_subscription(db,OWNER,{"key":"x:creator","name":"Creator","following":False})
        self.assertEqual(cur.execute.call_args.args[1],(OWNER,"x:creator"))
    def test_reject_account_override(self):
        with self.assertRaises(ValueError):
            change_subscription(MagicMock(),OWNER,{"key":"x:creator","name":"Creator","following":True,"accountId":OWNER})

    def test_follow_boost_requires_exact_namespace(self):
        profile={"followed_creator_ids":[OWNER],"followed_creators":["Creator"],
                 "external_subscription_keys":["x:Exact"]}
        self.assertTrue(is_followed({"platform":"Mobster","channel_id":OWNER},profile))
        self.assertFalse(is_followed({"platform":"Instagram","channel_id":OWNER,"uploader":"Creator"},profile))
        self.assertTrue(is_followed({"platform":"Twitter","channel_id":"Exact"},profile))
        self.assertFalse(is_followed({"platform":"Instagram","channel_id":"Exact"},profile))
        self.assertFalse(is_followed({"platform":"X","uploader":"Exact"},profile))

    def test_federated_subscription_requires_instance_identity(self):
        profile={"external_subscription_keys":["peertube:https://a.example/accounts/name"]}
        self.assertTrue(is_followed({"platform":"PeerTube","channel_url":"https://a.example/accounts/name"},profile))
        self.assertFalse(is_followed({"platform":"PeerTube","channel_url":"https://b.example/accounts/name"},profile))
