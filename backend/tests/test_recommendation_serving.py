"""Cross-client scorer parity and public ranking diagnostics contract."""
import unittest
from pathlib import Path

from backend.mobster.recommendation import engine, service, multitask_ranker


class RecommendationServingTests(unittest.TestCase):
    def test_portable_scorer_source_parity(self):
        root = Path(__file__).resolve().parents[2]
        android = root / "app/src/main/python/multitask_ranker.py"
        server = root / "backend/mobster/recommendation/multitask_ranker.py"
        self.assertEqual(android.read_text(encoding="utf-8"), server.read_text(encoding="utf-8"))

    def test_satisfaction_is_separate_from_completion(self):
        events = [
            {"url": "one", "title": "science", "type": "watch_complete", "surface": "home"},
            {"url": "one", "title": "science", "type": "not_satisfied", "surface": "home"},
        ]
        stats = multitask_ranker.build_outcomes({"feedback_events": events}, "home", engine._tokens)
        self.assertLess(multitask_ranker.outcome_score({"title": "science"}, stats, engine._tokens), 0)
        self.assertEqual(multitask_ranker.outcome_score({"title": "football"}, stats, engine._tokens), 0)

    def test_context_contains_only_public_version_and_surface(self):
        for surface in ("home", "shorts", "music", "topic", "creator"):
            self.assertEqual(service.ranking_context(surface),
                {"rankerVersion": service.RANKING_SERVING_VERSION, "surface": surface})
        with self.assertRaises(ValueError):
            service.ranking_context("unknown")


if __name__ == "__main__":
    unittest.main()
