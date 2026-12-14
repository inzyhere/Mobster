import json
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, "app/src/main/python")
import recommendation_engine as ranker


class WatchFeedbackTest(unittest.TestCase):
    def test_hidden_creator_is_scoped_to_platform_even_during_ranking_failure(self):
        items = [
            {"url": "a", "uploader": " Creator ", "platform": "YouTube"},
            {"url": "b", "uploader": "Creator", "platform": "Vimeo"},
            {"url": "c", "uploader": "Another", "platform": "YouTube"},
        ]
        profile = {"hidden_creators": ["youtube:creator"], "blocked_urls": ["c"]}
        ranked = ranker.rank_candidates(items, profile, use_neural=False)
        self.assertEqual(["b"], [row["url"] for row in ranked])
        with patch.object(ranker, "rank_candidates", side_effect=RuntimeError):
            fallback = json.loads(ranker.rank_candidates_json(items, profile))
        self.assertEqual([items[1]], fallback)
