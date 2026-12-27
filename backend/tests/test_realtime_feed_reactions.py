import unittest
from unittest.mock import MagicMock
from backend.mobster.realtime_scopes import parse_scopes, public_scope, scope_keys, reaction_snapshot

OWNER="10000000-0000-4000-8000-000000000001"
FIRST="20000000-0000-4000-8000-000000000001"
SECOND="20000000-0000-4000-8000-000000000002"

class RealtimeFeedReactionTests(unittest.TestCase):
    def test_canonical_batch_and_wakeup_routes(self):
        wire={"kind":"reactions","id":"feed","ids":[FIRST,SECOND]}
        scope=parse_scopes([wire])[0]
        self.assertEqual(public_scope(scope),wire)
        self.assertEqual(scope_keys(scope),("discussion:"+FIRST,"discussion:"+SECOND))

    def test_invalid_batches_are_rejected(self):
        for ids in ([],[FIRST,FIRST],[SECOND,FIRST],["invalid"],[FIRST]*13):
            with self.assertRaises(ValueError):
                parse_scopes([{"kind":"reactions","id":"feed","ids":ids}])
        with self.assertRaises(ValueError):
            parse_scopes([{"kind":"reactions","id":"feed","ids":[FIRST]},
                          {"kind":"chat","id":SECOND}])

    def test_authorized_batch_returns_only_selected_rows(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[(FIRST,True,False,8,4)]
        self.assertEqual(reaction_snapshot(db,OWNER,(FIRST,SECOND)),{"items":[
            {"postId":FIRST,"liked":True,"disliked":False,"likeCount":8,"commentCount":4}]})
        sql,params=cur.execute.call_args.args
        self.assertEqual(params,(OWNER,OWNER,OWNER,OWNER,OWNER,OWNER,OWNER,OWNER,[FIRST,SECOND],OWNER,OWNER))
        self.assertIn("account_block",sql)
        self.assertIn("c.moderation_state='approved'",sql)
        self.assertIn("m.parent_id IS NULL",sql)
        self.assertIn("r.state='approved'",sql)
        db.commit.assert_not_called()
