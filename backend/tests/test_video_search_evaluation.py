import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.mobster.video_search_evaluation import evaluate, load_cases, score
from backend.mobster.video_search import identity


def item(url, title="Suits S01E06", kind="video"):
    return {"url": url, "title": title, "content_type": kind}


class SearchEvaluationTests(unittest.TestCase):
    def test_correct_ranking(self):
        a = "https://example.org/watch/1"
        b = "https://example.org/watch/2"
        report = score("Suits S01E06", [item(a), item(b)], {identity(a): 3, identity(b): 0})
        self.assertEqual(report["condensed_ndcg"], 1)
        self.assertEqual(report["mrr"], 1)
        self.assertEqual(report["known_relevant_recall"], 1)

    def test_unknown_is_not_negative(self):
        a = "https://example.org/watch/1"
        b = "https://example.org/watch/2"
        report = score("Suits", [item(a), item(b)], {identity(b): 3})
        self.assertEqual(report["judgment_coverage"], .5)
        self.assertIsNone(report["mrr"])

    def test_detects_documents_duplicates_wrong_episode(self):
        a = "https://example.org/watch/1"
        report = score("Suits S01E06", [item(a, "Suits S02E06"),
            item(a + "?utm_source=x"), item("https://en.wikipedia.org/wiki/Suits", kind="web")], {})
        self.assertEqual(report["document_count"], 1)
        self.assertEqual(report["duplicate_count"], 1)
        self.assertEqual(report["wrong_episode_count"], 1)

    def test_empty_and_error_are_distinct(self):
        def fetch(q, k):
            if q == "error":
                raise RuntimeError("private")
            return []
        report = evaluate([("empty", "topic", {}), ("error", "topic", {})], fetch)
        self.assertEqual(report["zero_result_rate"], 1)
        self.assertEqual(report["errors"], 1)
        self.assertEqual(report["successful"], 1)
        self.assertIsNone(report["condensed_ndcg"])

    def test_empty_result_with_known_positive(self):
        report = score("Suits", [], {"https://example.org/watch/1": 3})
        self.assertEqual(report["known_relevant_recall"], 0)
        self.assertEqual(report["mrr"], 0)

    def test_conflicting_alias_judgments_are_rejected(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "cases.json"
            p.write_text(json.dumps([{"query": "x", "category": "topic", "judgments": {
                "https://youtu.be/abcdefghijk": 3,
                "https://www.youtube.com/watch?v=abcdefghijk": 0}}]))
            with self.assertRaises(ValueError):
                load_cases(p)
