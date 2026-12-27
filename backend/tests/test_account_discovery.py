import unittest
from unittest.mock import MagicMock
from backend.mobster.relationship_service import search_accounts
from backend.mobster.community_service import list_text_posts

OWNER = "11111111-1111-4111-8111-111111111111"
TARGET = "22222222-2222-4222-8222-222222222222"

class AccountDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value
        self.cur.fetchall.return_value = []

    def test_claimed_username_prefix_and_block_filter(self):
        self.cur.fetchall.return_value = [(TARGET, "abc_1", "Member")]
        result = search_accounts(self.conn, OWNER, {"query":" @ABC_ "})
        self.assertEqual(result["items"][0]["accountId"], TARGET)
        sql, args = self.cur.execute.call_args.args
        self.assertEqual(args, ("abc_", "abc`", OWNER, OWNER))
        self.assertIn("account_block", sql)
        self.assertIn("LIMIT 30", sql)

    def test_invalid_queries_never_hit_database(self):
        for query in ("ab","m_temp","a%b","abc@example.com"):
            with self.assertRaises(ValueError):
                search_accounts(self.conn, OWNER, {"query":query})
        self.conn.cursor.assert_not_called()

    def test_public_creator_posts_are_filtered(self):
        list_text_posts(self.conn, OWNER, creator_id=TARGET)
        sql, args = self.cur.execute.call_args.args
        self.assertIn("sp.creator_account_id = %s", sql)
        self.assertIn("ci.moderation_state = 'approved'", sql)
        self.assertIn("account_block", sql)
        # Public like counts also apply the viewer's bidirectional block filter.
        self.assertIn("feed_item_feedback", sql)
        self.assertEqual(sql.count("%s"), len(args))
        self.assertEqual(args, [OWNER,OWNER,OWNER,OWNER,OWNER,OWNER,TARGET,21])

    def test_creator_filter_cannot_select_private_owner_posts(self):
        with self.assertRaises(ValueError):
            list_text_posts(self.conn, OWNER, own=True, creator_id=TARGET)
        self.conn.cursor.assert_not_called()
