import unittest
from backend.mobster.provider_batch import filter_hidden_creators


class ProviderCreatorFilterTests(unittest.TestCase):
    def test_filter_keeps_lane_and_merged_continuation(self):
        hidden = {"id": "a", "provider": "peertube", "creator": "Example"}
        visible = {"id": "b", "provider": "openverse", "creator": "Example"}
        page = {"items": [hidden, visible], "lanes": [
            {"items": [hidden], "status": "ok", "hasMore": True, "continuation": {"cursor": "next"}},
            {"items": [visible], "status": "ok", "hasMore": False, "continuation": None}]}
        result = filter_hidden_creators(page, {"hidden_creators": ["peertube:example"]})
        self.assertEqual(result["items"], [visible])
        self.assertEqual(result["lanes"][0]["items"], [])
        self.assertTrue(result["lanes"][0]["hasMore"])
        self.assertEqual(result["lanes"][0]["continuation"], {"cursor": "next"})
        self.assertEqual(page["items"], [hidden, visible])

    def test_no_preferences_preserve_original_page(self):
        page = {"items": [], "lanes": []}
        self.assertIs(filter_hidden_creators(page, {}), page)
