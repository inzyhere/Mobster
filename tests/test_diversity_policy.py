import sys
import unittest
from pathlib import Path

sys.path.insert(0, "app/src/main/python")
from diversity_policy import DiversityPolicy


def tokenize(text):
    return str(text or "").casefold().split()


def item(title, creator, url):
    return {"title": title, "uploader": creator, "url": url, "platform": "Mobster"}


class DiversityTests(unittest.TestCase):
    def policy(self, **kwargs):
        params = dict(tokenize=tokenize, surface="home", query="", positive={"cricket"},
                      negative={"gambling"}, seen={"old"})
        params.update(kwargs)
        return DiversityPolicy(**params)

    def test_redundancy_and_near_tie_exploration(self):
        policy = self.policy()
        policy.record(item("cricket match highlights", "same", "first"))
        repetitive = item("cricket match highlights", "same", "second")
        novel = item("filmmaking camera", "different", "third")
        self.assertGreater(policy.redundancy(repetitive), policy.redundancy(novel))
        remaining = [(10, 0, repetitive), (9.5, 1, novel),
                     (9.4, 2, item("gambling", "third", "fourth"))]
        self.assertEqual(policy.choose(remaining, 0, 3), 0)
        self.assertEqual(policy.choose(remaining, 0, 4), 1)

    def test_no_forced_exploration_for_weak_seen_or_negative_candidates(self):
        policy = self.policy()
        policy.record(item("cricket", "same", "first"))
        remaining = [(10, 0, item("cricket", "same", "second")),
                     (9.9, 1, item("gambling", "other", "third")),
                     (9.8, 2, item("cooking", "other", "old")),
                     (7, 3, item("filmmaking", "other", "fourth"))]
        self.assertEqual(policy.choose(remaining, 0, 4), 0)

    def test_explicit_query_or_disabled_personalization(self):
        rows = [(10, 0, item("cricket", "one", "first")),
                (9, 1, item("cooking", "two", "second")),
                (8, 2, item("film", "three", "third"))]
        for policy in (self.policy(query="cricket"), self.policy(strength=0),
                       self.policy(surface="creator")):
            policy.record(item("cricket", "one", "prior"))
            self.assertEqual(policy.choose(rows, 0, 4), 0)
        self.assertEqual(self.policy(query="cricket").redundancy(rows[0][2]), 0)

    def test_portable_source_parity(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual((root / "app/src/main/python/diversity_policy.py").read_bytes(),
                         (root / "backend/mobster/recommendation/diversity_policy.py").read_bytes())


if __name__ == "__main__":
    unittest.main()
