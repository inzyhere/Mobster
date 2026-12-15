import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from backend.mobster.feed_repository import PostgresFeedRepository, InvalidFeedCursor
from backend.mobster.recommendation import hybrid_recall


class HybridRecallTests(unittest.TestCase):
    def test_round_robin_dedup_and_cap(self):
        self.assertEqual(hybrid_recall.blend_lanes(
            (["a", "b", "c"], ["b", "d"], ["e"]), excluded={"a"}, limit=4),
            ["b", "d", "e", "c"])
        self.assertEqual(len(hybrid_recall.blend_lanes((range(100),))), 12)

    def test_opt_out_does_not_query(self):
        connection = MagicMock()
        self.assertEqual(hybrid_recall.recall(connection, {"personalization_strength": 0},
            {}, surface="home", account_id=None, excluded=set(), use_ann=True), [])
        connection.cursor.assert_not_called()

    def test_cursor_preserves_hybrid_ledger_after_pending_drained(self):
        repo = PostgresFeedRepository(MagicMock(), b"x" * 32)
        keys = [str(uuid.UUID(int=i)) for i in range(1, 93)]
        stamp = datetime(2026, 12, 3, tzinfo=timezone.utc)
        token = repo._encode_cursor("home", stamp, keys[0], None, None,
                                    pending=keys[:80], injected=keys[80:], older=True)
        self.assertLess(len(token), 4096)
        decoded = repo._decode_cursor(token, "home", None, None)
        self.assertEqual(decoded["pending"], keys[:80])
        self.assertEqual(decoded["injected"], keys[80:])
        token = repo._encode_cursor("home", stamp, keys[0], None, None,
                                    injected=decoded["injected"])
        self.assertEqual(repo._decode_cursor(token, "home", None, None)["injected"], keys[80:])
        with self.assertRaises(InvalidFeedCursor):
            repo._decode_cursor(token, "shorts", None, None)

    def test_ann_is_optional(self):
        with patch.object(hybrid_recall, "topic_ids", return_value=["topic"]), \
             patch.object(hybrid_recall.vector_index, "recall_ids") as ann:
            result = hybrid_recall.recall(MagicMock(), {}, {}, surface="home",
                account_id=None, excluded=set())
            self.assertEqual(result, ["topic"])
            ann.assert_not_called()
    

    def test_topic_recall_checks_account_before_limit(self):
        connection = MagicMock()
        owner = str(uuid.UUID(int=1))
        hybrid_recall.topic_ids(connection, ["music"], surface="music", account_id=owner)
        sql, params = connection.cursor.return_value.__enter__.return_value.execute.call_args.args
        self.assertIn("account_block", sql)
        self.assertIn("feed_item_feedback", sql)
        self.assertEqual(params[3:8], (owner,)*5)
        self.assertEqual(sql.count("%s"), len(params))

    def test_ann_failure_does_not_discard_topic_lane(self):
        connection = MagicMock()
        with patch.object(hybrid_recall,"topic_ids",return_value=["topic"]), \
             patch.object(hybrid_recall.vector_index,"interest_query_vectors",return_value=[[1.]]), \
             patch.object(hybrid_recall.vector_index,"recall_ids",side_effect=RuntimeError("missing index")):
            self.assertEqual(hybrid_recall.recall(connection, {}, {}, surface="home",
                account_id=None, excluded=set(), use_ann=True), ["topic"])
        sqls = [call.args[0] for call in connection.cursor.return_value.__enter__.return_value.execute.call_args_list]
        self.assertIn("ROLLBACK TO SAVEPOINT mobster_ann_recall",sqls)
        self.assertIn("RELEASE SAVEPOINT mobster_ann_recall",sqls)

    def test_multiple_ann_queries_share_existing_cap(self):
        with patch.object(hybrid_recall,"topic_ids",return_value=["topic"]), \
             patch.object(hybrid_recall.vector_index,"interest_query_vectors",return_value=[[1.],[2.],[3.]]), \
             patch.object(hybrid_recall.vector_index,"recall_ids",side_effect=[["a","b"],["a","c"],["d"]]) as ann:
            result=hybrid_recall.recall(MagicMock(), {}, {}, surface="home",
                account_id=None, excluded={"b"}, use_ann=True)
        self.assertEqual(result,["topic","a","c","d"])
        self.assertEqual(ann.call_count,3)
        self.assertTrue(all(call.kwargs["limit"]==8 for call in ann.call_args_list))


if __name__ == "__main__":
    unittest.main()
