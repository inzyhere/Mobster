import sys
import unittest

sys.path.insert(0, "app/src/main/python")
from recommendation_evaluation import evaluate, promotion_review


class EvaluationTests(unittest.TestCase):
    def case(self):
        return {"candidates": [{"url": "bad"}, {"url": "good"}, {"url": "unknown"}],
                "judgments": {"bad": -1, "good": 3}, "profile": {}}

    def test_improvement_requires_enough_paired_cases(self):
        base = lambda rows, p, s: rows
        better = lambda rows, p, s: [rows[1], rows[0], rows[2]]
        report = evaluate([self.case()], base, better, k=2)
        self.assertGreater(report["paired_ndcg_delta"], 0)
        self.assertEqual(promotion_review(report), "insufficient_evidence")
        report = evaluate([self.case() for _ in range(30)], base, better, k=2)
        self.assertEqual(promotion_review(report), "eligible_for_review")

    def test_unknown_is_not_negative_and_coverage_is_visible(self):
        rank = lambda rows, p, s: [rows[1], rows[2]]
        report = evaluate([self.case()], rank, rank, k=2)
        self.assertEqual(report["baseline"]["negative_rate"], 0)
        self.assertEqual(report["baseline"]["judgment_coverage"], .5)

    def test_ineligible_candidate_is_rejected(self):
        case = self.case()
        case["profile"] = {"blocked_urls": ["bad"]}
        rank = lambda rows, p, s: rows
        with self.assertRaises(ValueError):
            evaluate([case], rank, rank)

    def test_missing_positive_judgments_do_not_fabricate_quality(self):
        case = self.case()
        case["judgments"] = {"bad": -1}
        rank = lambda rows, p, s: rows
        report = evaluate([case], rank, rank)
        self.assertEqual(report["cases"], 0)
        self.assertIsNone(report["paired_ndcg_delta"])


if __name__ == "__main__":
    unittest.main()
