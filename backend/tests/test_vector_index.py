import math
import unittest
from unittest.mock import MagicMock
from backend.mobster.recommendation import vector_index as index


class VectorIndexTests(unittest.TestCase):
    def test_unicode_deterministic_normalized_features(self):
        vector = index.encode_title("हिंदी फिल्म कहानी Kotlin")
        self.assertEqual(vector, index.encode_title("हिंदी फिल्म कहानी Kotlin"))
        self.assertEqual(len(vector), 128)
        self.assertAlmostEqual(sum(v*v for v in vector), 1.)
        self.assertIsNone(index.encode_title("the video"))

    def test_query_without_positive_evidence_is_neutral(self):
        self.assertIsNone(index.query_vector([]))
        self.assertIsNone(index.query_vector([("cricket", -1)]))
        self.assertIsNotNone(index.query_vector([("cricket", 1), ("football", -1)]))

    def test_recall_rechecks_current_eligibility(self):
        connection = MagicMock()
        cur = connection.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value = [("candidate",)]
        result = index.recall_ids(connection, index.encode_title("cricket"),
            surface="shorts", account_id="00000000-0000-0000-0000-000000000001", limit=999)
        self.assertEqual(result, ["candidate"])
        sql, params = cur.execute.call_args.args
        for expression in ("c.visibility = 'public'", "c.rights_state = 'cleared'",
                           "v.source_updated_at = c.updated_at", "account_block",
                           "feed_item_feedback", "c.is_short", "v.embedding <=>"):
            self.assertIn(expression, sql)
        self.assertEqual(sql.count("%s"), len(params))
        self.assertEqual(params[-1], 80)

    def test_zero_vector_and_unsupported_surface(self):
        with self.assertRaises(ValueError):
            index.vector_literal([0.] * 128)
        with self.assertRaises(ValueError):
            index.recall_ids(MagicMock(), index.encode_title("cricket"), surface="creator")

    def test_refresh_rechecks_source_before_upsert(self):
        connection = MagicMock()
        cur = connection.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value = [("candidate", "Cricket match", "version")]
        cur.rowcount = 1
        result = index.refresh_batch(connection, limit=1)
        self.assertEqual(result, {"scanned": 1, "written": 1, "nextAfterId": "candidate"})
        sql, params = cur.execute.call_args.args
        self.assertIn("c.updated_at = %s", sql)
        self.assertIn("c.visibility = 'public'", sql)
        self.assertEqual(sql.count("%s"), len(params))
        connection.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
