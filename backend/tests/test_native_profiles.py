import unittest
from unittest.mock import MagicMock
from backend.mobster.relationship_service import set_block, public_profile, list_relationships

OWNER = "11111111-1111-4111-8111-111111111111"
TARGET = "22222222-2222-4222-8222-222222222222"

class NativeProfileTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value

    def test_block_removes_both_follows(self):
        self.cur.fetchone.return_value = (1,)
        self.assertTrue(set_block(self.conn, OWNER, {"targetId": TARGET,"blocked":True})["blocked"])
        sql, args = self.cur.execute.call_args.args
        self.assertIn("DELETE FROM account_follow",sql)
        self.assertEqual(args,(OWNER,TARGET,TARGET,OWNER))
        self.conn.commit.assert_not_called()

    def test_unblock_only_own_edge(self):
        set_block(self.conn,OWNER,{"targetId":TARGET,"blocked":False})
        sql,args = self.cur.execute.call_args.args
        self.assertIn("DELETE FROM account_block",sql)
        self.assertEqual(args,(OWNER,TARGET))

    def test_profile_hides_temporary_username(self):
        self.cur.fetchone.side_effect = [(TARGET,"m_temp","","Bio",False), (2,), (3,), (4,), None]
        result = public_profile(self.conn,OWNER,TARGET)
        self.assertEqual(result["username"],"")
        self.assertEqual((result["followerCount"], result["followingCount"], result["publishedCount"]), (2,3,4))
        from backend.mobster.community_service import PUBLIC_POST_VISIBILITY
        self.assertIn(PUBLIC_POST_VISIBILITY,self.cur.execute.call_args_list[3].args[0])
        from backend.mobster.creator_assets import ASSET_GATE
        from backend.mobster.community_service import native_catalogue_filter
        count_sql, count_args = self.cur.execute.call_args_list[3].args
        self.assertIn("UNION ALL",count_sql)
        self.assertIn(ASSET_GATE,count_sql)
        self.assertIn(native_catalogue_filter,count_sql)
        self.assertIn("mobster_profile_avatar",count_sql)
        self.assertIn("sp.publication_state='published'",count_sql)
        self.assertEqual(count_args,(TARGET,OWNER,OWNER,TARGET,OWNER,OWNER))
        self.assertIn("account_block",self.cur.execute.call_args_list[0].args[0])

    def test_blocked_profiles_unavailable(self):
        self.cur.fetchone.return_value = None
        with self.assertRaises(ValueError):
            public_profile(self.conn,OWNER,TARGET)

    def test_other_block_list_private(self):
        with self.assertRaises(PermissionError):
            list_relationships(self.conn,OWNER,TARGET,"blocked")
        self.conn.cursor.assert_not_called()

    def test_public_list_is_filtered(self):
        self.cur.fetchone.return_value = (TARGET,"member","Member","",False)
        self.cur.fetchall.return_value = []
        list_relationships(self.conn,OWNER,TARGET,"followers")
        sql,args = self.cur.execute.call_args.args
        self.assertIn("account_follow",sql)
        self.assertIn("account_block",sql)
        self.assertEqual(args,[TARGET,OWNER,OWNER,TARGET,TARGET,31])
