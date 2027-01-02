import unittest
from unittest.mock import MagicMock, Mock, patch

from backend.mobster.rate_limit import DatabaseRateLimitMiddleware


class RateLimitTransactionTests(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.cursor = self.db.cursor.return_value.__enter__.return_value
        self.factory = Mock(return_value=self.db)
        self.middleware = DatabaseRateLimitMiddleware(Mock(), self.factory, b"x" * 32)
        self.buckets = [("a", 6, 60), ("b", 3, 60), ("c", 60, 86400)]

    @patch("backend.mobster.rate_limit.time.time", return_value=121)
    def test_one_connection_and_commit_for_three_buckets(self, clock):
        self.cursor.fetchone.side_effect = [(1,), (2,), (3,)]
        self.assertEqual(self.middleware._consume_many(self.buckets), (True, 86279))
        self.factory.assert_called_once()
        self.db.commit.assert_called_once()
        self.db.close.assert_called_once()
        self.assertEqual([c.args[1] for c in self.cursor.execute.call_args_list],
                         [("a", 120, 6), ("b", 120, 3), ("c", 0, 60)])
        clock.assert_called_once()

    @patch("backend.mobster.rate_limit.time.time", return_value=121)
    def test_denial_commits_prefix_and_does_not_charge_later_bucket(self, _):
        self.cursor.fetchone.side_effect = [(1,), None]
        self.assertEqual(self.middleware._consume_many(self.buckets), (False, 59))
        self.assertEqual(self.cursor.execute.call_count, 2)
        self.db.commit.assert_called_once()
        self.db.rollback.assert_not_called()

    @patch("backend.mobster.rate_limit.time.time", return_value=121)
    def test_first_denial_does_not_charge_global_buckets(self, _):
        self.cursor.fetchone.return_value = None
        self.assertEqual(self.middleware._consume_many(self.buckets), (False, 59))
        self.assertEqual(self.cursor.execute.call_count, 1)
        self.db.commit.assert_called_once()

    @patch("backend.mobster.rate_limit.time.time", return_value=121)
    def test_failure_rolls_back_all_charges(self, _):
        self.cursor.fetchone.return_value = (1,)
        self.cursor.execute.side_effect = [None, RuntimeError("database failed")]
        with self.assertRaises(RuntimeError):
            self.middleware._consume_many(self.buckets)
        self.db.rollback.assert_called_once()
        self.db.commit.assert_not_called()
        self.db.close.assert_called_once()

    @patch("backend.mobster.rate_limit.time.time", return_value=97)
    def test_cleanup_once_and_bounded(self, _):
        self.middleware._cleanup_due = Mock(return_value=True)
        self.cursor.fetchone.side_effect = [(1,), (1,), (1,), (True,), ('0',)]
        self.middleware._consume_many(self.buckets)
        self.assertEqual(self.cursor.execute.call_count, 8)
        sqls=[c.args[0] for c in self.cursor.execute.call_args_list]
        self.assertTrue(any("LIMIT 256 FOR UPDATE SKIP LOCKED" in sql for sql in sqls))
        self.assertTrue(any("pg_try_advisory_xact_lock" in sql for sql in sqls))
        self.db.commit.assert_called_once()

    @patch("backend.mobster.rate_limit.time.time", return_value=121)
    def test_saturated_counter_not_modified(self, _):
        self.cursor.fetchone.return_value = None
        self.assertEqual(self.middleware._consume_many(self.buckets), (False,59))
        self.assertIn("WHERE api_rate_limit_bucket.request_count < %s",self.cursor.execute.call_args.args[0])
        self.db.commit.assert_called_once()

    def test_cleanup_is_monotonic_and_throttled(self):
        self.middleware._next_cleanup=120
        with patch("backend.mobster.rate_limit.time.monotonic",side_effect=[119,120,121,240]):
            self.assertFalse(self.middleware._cleanup_due())
            self.assertTrue(self.middleware._cleanup_due())
            self.assertFalse(self.middleware._cleanup_due())
            self.assertTrue(self.middleware._cleanup_due())

    @patch("backend.mobster.rate_limit.time.time",return_value=121)
    def test_maintenance_failure_does_not_undo_admission(self,_):
        self.middleware._cleanup_due=Mock(return_value=True)
        self.cursor.fetchone.side_effect=[(1,), (1,), (1,), (True,), ('0',)]
        self.cursor.execute.side_effect=[None,None,None,None,None,None,RuntimeError("cleanup timeout")]
        self.assertEqual(self.middleware._consume_many(self.buckets),(True,86279))
        self.db.commit.assert_called_once()
        self.db.rollback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
