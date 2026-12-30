import unittest
from mobster.portable_runtime_acl import EXECUTE,privileges

class PortableAclPolicyTests(unittest.TestCase):
    def test_known_scopes_and_unreviewed_relations(self):
        self.assertEqual(privileges('mobster_operator_authority'),'SELECT')
        self.assertEqual(privileges('mobster_operator_audit'),'INSERT')
        self.assertEqual(privileges('mobster_legacy_review_retirement'),'')
        self.assertEqual(privileges('mobster_operator_claim_evidence_review'),'')
        self.assertEqual(privileges('mobster_rights_claim'),'')
        self.assertEqual(privileges('new_unreviewed_table'),'')
        self.assertEqual(privileges('fluxhub_moderator'),'SELECT')
        self.assertIn('INSERT',privileges('mobster_auth_factor'))

    def test_no_internal_or_wildcard_function_grants(self):
        self.assertIn('mobster_operator_claim_decide(uuid,bytea,uuid,bytea)',EXECUTE)
        self.assertIn('mobster_status_push_destination(bytea,uuid,uuid)',EXECUTE)
        self.assertFalse(any('snapshot' in name or 'admitted(' in name or
            'enqueue(' in name or '*' in name or 'require_active_publication' in name for name in EXECUTE))
        self.assertEqual(len(EXECUTE),len(set(EXECUTE)))
