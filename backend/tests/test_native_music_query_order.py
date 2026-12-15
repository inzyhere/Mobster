import unittest
from backend.mobster.recommendation.service import native_music_query_order

class NativeMusicQueryOrderTests(unittest.TestCase):
    def test_exact_title_wins_over_personalized_prefix(self):
        rows={"fav":{"title":"Winner Takes It All Live","creatorName":"ABBA"},
              "exact":{"title":"The Winner Takes It All","creatorName":"Other"},
              "match":{"title":"Winner Takes It All","creatorName":"ABBA"}}
        self.assertEqual(native_music_query_order(list(rows),rows,"winner takes it all")[0],"match")
    def test_exact_artist_above_topic_only(self):
        rows={"topic":{"title":"Concert","creatorName":"Other","topicNames":["abba"]},
              "artist":{"title":"Dancing Queen","creatorName":"ABBA"}}
        self.assertEqual(native_music_query_order(list(rows),rows,"abba"),["artist","topic"])
    def test_no_candidate_loss_and_empty_query(self):
        rows={"a":{"title":"Song"},"b":{"title":"Song"}}
        self.assertEqual(native_music_query_order(["b","a"],rows,"song"),["b","a"])
        self.assertEqual(native_music_query_order(["b","a"],rows,""),["b","a"])

    def test_database_relevance_tier_is_authoritative(self):
        rows={"fuzzy":{"title":"Song","searchTier":1},
              "lexical":{"title":"Song remastered","searchTier":4}}
        self.assertEqual(native_music_query_order(list(rows),rows,"song"),["lexical","fuzzy"])
