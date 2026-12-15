import unittest
from unittest.mock import MagicMock, patch
from backend.mobster.realtime_events import cursor_value, replay, emit, TOPICS

OWNER="10000000-0000-4000-8000-000000000001"

class RealtimeEventsTests(unittest.TestCase):
    def db(self,rows):
        db=MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchall.return_value=rows
        return db

    def test_initial_snapshot_and_retention_gap(self):
        for after,rows in [(None,[(300,None,None)]),("1",[(300,45,"notifications")]),
                           ("301",[(300,None,None)]),("298",[(300,299,"content"),(300,301,"library")])]:
            with self.subTest(after=after):
                result=replay(self.db(rows),OWNER,after)
                self.assertTrue(result["reset"])
                self.assertEqual(result["cursor"],"300")
                self.assertEqual(result["events"],[])
                self.assertEqual(result["topics"],list(TOPICS))

    def test_replay_never_skips_remaining_events(self):
        db=self.db([(5,3,"notifications"),(5,4,"library")])
        result=replay(db,OWNER,"2",2)
        self.assertFalse(result["reset"])
        self.assertEqual(result["cursor"],"4")
        self.assertTrue(result["hasMore"])
        self.assertEqual(result["events"],[{"sequence":"3","topic":"notifications"},
                                            {"sequence":"4","topic":"library"}])
        params=db.cursor.return_value.__enter__.return_value.execute.call_args.args[1]
        self.assertEqual(params,(OWNER,OWNER,2,2,2))

    def test_no_change_or_inactive_account(self):
        result=replay(self.db([(3,None,None)]),OWNER,"3")
        self.assertFalse(result["reset"])
        self.assertFalse(result["hasMore"])
        with self.assertRaises(PermissionError):
            replay(self.db([]),OWNER,"0")

    def test_invalid_cursor(self):
        for raw in ("", "-1", "1.0", "١", "9223372036854775808", "1 "*20, None, 1):
            with self.assertRaises(ValueError):
                cursor_value(raw)

    @patch.dict("os.environ",{"MOBSTER_REALTIME_ENABLED":"true"})
    def test_emit_uses_caller_transaction(self):
        db=self.db([])
        emit(db,OWNER,"library")
        db.cursor.return_value.__enter__.return_value.execute.assert_called_once_with(
            "SELECT mobster_realtime_emit(%s,%s)",(OWNER,"library"))
        db.commit.assert_not_called()
        with self.assertRaises(ValueError):
            emit(db,OWNER,"private-message")
