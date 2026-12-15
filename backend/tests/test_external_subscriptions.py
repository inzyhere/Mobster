import unittest
from unittest.mock import MagicMock
from backend.mobster.external_creator_identity import creator_key,validate_key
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
