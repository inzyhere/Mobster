import unittest
from backend.mobster.open_music_discovery import normalize_track


class OpenMusicTests(unittest.TestCase):
    def setUp(self):
        self.row = {"id": "12345678-1234-4234-8234-123456789abc",
                    "category": "music", "mature": False, "title": "Example",
                    "creator": "Artist", "license": "by",
                    "license_url": "https://creativecommons.org/licenses/by/4.0/",
                    "foreign_landing_url": "https://example.org/song",
                    "url": "https://example.org/private.mp3", "duration": 120000}

    def test_source_metadata_only(self):
        item = normalize_track(self.row)
        self.assertEqual(item["durationMs"], 120000)
        self.assertNotIn("url", item)
        self.assertEqual(item["sourcePage"], self.row["foreign_landing_url"])

    def test_reject_noncommercial_mature_mismatched_license(self):
        for change in ({"license": "by-nc"}, {"mature": True},
                       {"category": "sound_effect"}, {"license_url": "https://example.org/license"},
                       {"license": "cc0"}, {"foreign_landing_url": "http://example.org"},
                       {"creator": ""}):
            self.assertIsNone(normalize_track(dict(self.row, **change)))


if __name__ == "__main__":
    unittest.main()
