import unittest
from backend.mobster.recommendation.service import coarse_language_hints

class ColdStartContextTests(unittest.TestCase):
    def test_base_languages_only(self):
        self.assertEqual(coarse_language_hints("hi-IN,en-US;q=0.8,ur;q=0.5"),["hi","en","ur"])
    def test_invalid_or_disabled_preferences(self):
        self.assertEqual(coarse_language_hints("*,xx;q=0,en;q=nan,und"),[])
        self.assertEqual(coarse_language_hints("a"*300),[])
    def test_deduplication_and_bound(self):
        self.assertEqual(coarse_language_hints("en-US,en-GB,hi,ur,fr"),["en","hi","ur"])
