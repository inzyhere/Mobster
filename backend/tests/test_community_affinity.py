import unittest

from mobster.recommendation import community_affinity as affinity
from mobster.recommendation import engine


class CommunityAffinityTests(unittest.TestCase):
    def cohort(self, count):
        return [(str(i), ["a", "b", "b", "private"]) for i in range(count)]

    def test_small_cohort_and_duplicate_accounts_suppressed(self):
        rows = self.cohort(19)
        self.assertEqual(affinity.build_neighbors(rows + rows,
            consented_accounts={key for key, _ in rows}, public_ids={"a", "b"}), {})

    def test_only_separately_consented_contributors_and_public_items(self):
        rows = self.cohort(25)
        consented = {str(i) for i in range(20)}
        graph = affinity.build_neighbors(rows, consented_accounts=consented,
                                         public_ids={"a", "b"})
        self.assertEqual(set(graph), {"a", "b"})
        self.assertEqual(graph["a"], (("b", .5),))
        self.assertNotIn("private", graph)
        self.assertEqual(affinity.build_neighbors(rows, consented_accounts=set(),
                                                 public_ids={"a", "b"}), {})

    def test_boost_only_for_currently_eligible_candidates(self):
        graph = {"a": (("b", .5), ("c", 1.0), ("a", 1.0))}
        self.assertEqual(affinity.candidate_boosts(graph, ["a"], eligible_ids={"a", "b"}),
                         {"b": .175})

    def test_engine_boost_is_optional_bounded_and_disabled_with_personalization(self):
        rows = [{"url": "a", "title": "Example", "platform": "Mobster"},
                {"url": "b", "title": "Example", "platform": "Mobster"}]
        self.assertEqual(engine.rank_candidates(rows)[0]["url"], "a")
        self.assertEqual(engine.rank_candidates(rows, community_boosts={"b": 100})[0]["url"], "b")
        self.assertEqual(engine.rank_candidates(rows, {"personalization_strength": 0},
                                                community_boosts={"b": 100})[0]["url"], "a")
        self.assertEqual([x["url"] for x in engine.rank_candidates(rows,
            {"blocked_urls": ["b"]}, community_boosts={"b": 100})], ["a"])


if __name__ == "__main__":
    unittest.main()
