import unittest
from unittest.mock import MagicMock, patch
from backend.mobster.realtime_producers import drain

OWNER="10000000-0000-4000-8000-000000000001"

class ProducerRelayTests(unittest.TestCase):
    def setup_db(self,rows):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=(True,)
        cur.fetchall.return_value=rows
        return db,cur

    @patch.dict("os.environ",{"MOBSTER_REALTIME_ENABLED":"true"})
    def test_coalesces_only_claimed_rows_and_commits(self):
        db,cur=self.setup_db([(8,OWNER,"comments"),(10,OWNER,"comments"),(15,OWNER,"uploads")])
        self.assertEqual(drain(lambda:db),3)
        emits=[call.args[1] for call in cur.execute.call_args_list
               if call.args[0]=="SELECT mobster_realtime_emit(%s,%s)"]
        self.assertEqual(emits,[(OWNER,"comments"),(OWNER,"uploads")])
        self.assertEqual(cur.execute.call_args.args[1],([8,10,15],))
        db.commit.assert_called_once()
        db.close.assert_called_once()

    @patch.dict("os.environ",{"MOBSTER_REALTIME_ENABLED":"true"})
    def test_failure_rolls_back_without_acknowledging_rows(self):
        db,cur=self.setup_db([(8,OWNER,"comments")])
        def fail(sql,*args):
            if sql.startswith("SELECT mobster_realtime_emit"):
                raise RuntimeError("unavailable")
        cur.execute.side_effect=fail
        with self.assertRaises(RuntimeError):
            drain(lambda:db)
        db.commit.assert_not_called()
        db.rollback.assert_called_once()
        db.close.assert_called_once()
        self.assertFalse(any(c.args[0].startswith("DELETE") for c in cur.execute.call_args_list))

    @patch.dict("os.environ",{"MOBSTER_REALTIME_ENABLED":"false"})
    def test_disabled_does_not_connect(self):
        connect=MagicMock()
        self.assertEqual(drain(connect),0)
        connect.assert_not_called()

    @patch.dict("os.environ",{"MOBSTER_REALTIME_ENABLED":"true"})
    def test_competing_drainer_does_not_claim(self):
        db,cur=self.setup_db([])
        cur.fetchone.return_value=(False,)
        self.assertEqual(drain(lambda:db),0)
        cur.fetchall.assert_not_called()
        db.rollback.assert_called_once()
