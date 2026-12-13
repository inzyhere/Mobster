import sys
import unittest
from pathlib import Path

sys.path.insert(0, "app/src/main/python")
import contextual_exploration as exploration
from diversity_policy import DiversityPolicy


def tokenize(text):
    return str(text or "").casefold().split()


def item(title, url="one"):
    return {"title": title, "url": url, "uploader": url}


class ContextualExplorationTests(unittest.TestCase):
    def test_positive_negative_and_unobserved_arms(self):
        arms = exploration.build([(item("cricket"), 1, 4.),
                                  (item("cooking"), -1, 4.)], tokenize)
        self.assertGreater(exploration.bonus(item("cricket"), arms, tokenize), 0)
        self.assertLess(exploration.bonus(item("cooking"), arms, tokenize), 0)
        self.assertAlmostEqual(exploration.bonus(item("filmmaking"), arms, tokenize), 0)

    def test_empty_history_and_bounded_scores(self):
        self.assertEqual(exploration.bonus(item("cricket"), {}, tokenize), 0)
        arms = exploration.build([(item("cricket"), 1, 4.)] * 1000, tokenize)
        self.assertLessEqual(arms["cricket"][0], exploration.MAX_EXAMPLES)
        self.assertLessEqual(exploration.bonus(item("cricket"), arms, tokenize), .6)

    def test_adaptive_bonus_cannot_bypass_exploration_guards(self):
        policy = DiversityPolicy(tokenize=tokenize, surface="home", query="",
                                 negative={"blocked"}, adaptive_bonus=lambda row: .6)
        rows = [(10., 0, item("baseline", "a")),
                (9.9, 1, item("blocked", "b")),
                (7., 2, item("unrelated", "c"))]
        self.assertEqual(policy.choose(rows, 0, 4), 0)

    def test_bonus_changes_near_tie_only_on_exploration_slot(self):
        policy = DiversityPolicy(tokenize=tokenize, surface="home", query="",
                                 adaptive_bonus=lambda row: .6 if row["url"] == "b" else 0.)
        rows = [(10., 0, item("baseline", "a")),
                (9.9, 1, item("novel", "b")),
                (9.8, 2, item("other", "c"))]
        self.assertEqual(policy.choose(rows, 0, 3), 0)
        self.assertEqual(policy.choose(rows, 0, 4), 1)

    def test_portable_source_parity(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual((root / "app/src/main/python/contextual_exploration.py").read_bytes(),
                         (root / "backend/mobster/recommendation/contextual_exploration.py").read_bytes())


if __name__ == "__main__":
    unittest.main()
