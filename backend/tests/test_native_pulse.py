import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from backend.mobster.native_pulse import NativePulse, public_moment, expression, EXPRESSIONS

class NativePulseTests(unittest.TestCase):
    def test_privacy_floor_both_directions(self):
        now=datetime.now(timezone.utc)
        for n in (1,4,5,6,4):
            item=public_moment("moment",now,now+timedelta(seconds=30),{"excited":n},True)
            self.assertEqual(item["audienceVisible"],n>=5)
            self.assertEqual(item["participantCount"],n if n>=5 else 0)
            self.assertEqual(item["expressionCounts"],{"excited":n} if n>=5 else {})
            self.assertTrue(item["joined"])
            self.assertNotIn("participants",item)

    def test_twist_is_not_binary_approval(self):
        self.assertIn("disagreeing",EXPRESSIONS)
        self.assertEqual(expression("curious"),"curious")
        for bad in ("like","hate",None,{},["excited"]):
            with self.assertRaises(ValueError):
                expression(bad)

    def test_leave_does_not_extend_lifetime_or_require_live_room(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        owner="10000000-0000-4000-8000-000000000001"
        room="10000000-0000-4000-8000-000000000002"
        mid="10000000-0000-4000-8000-000000000003"
        self.assertTrue(NativePulse(db).leave(owner,room,mid)["left"])
        sql=cur.execute.call_args.args[0]
        self.assertIn("SET expression=NULL",sql)
        self.assertNotIn("activity_at",sql)
        self.assertEqual(cur.execute.call_args.args[1],(room,mid,owner))
