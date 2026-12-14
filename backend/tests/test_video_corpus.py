import unittest
from unittest.mock import MagicMock
from backend.mobster.video_corpus import harvest,validate_bundle
from backend.mobster.video_search import row

class CorpusTests(unittest.TestCase):
    def test_multi_provider_partial_and_duplicates(self):
        item=row("Public film","https://archive.org/details/film1",
            thumbnail="https://archive.org/services/img/film1",provider="Internet Archive")
        def archive(opener,query,page,count):
            return [item,item],False
        def peer(opener,query,page,count):
            raise OSError("unavailable")
        result=harvest(["film"],providers={"archive":archive,"peertube":peer},
            opener=MagicMock(),sleeper=lambda _:None)
        self.assertEqual(len(validate_bundle(result)),1)
        self.assertTrue(result["reports"][1]["partial"])

    def test_discard_nonvideo_and_untrusted_archive_domain(self):
        candidate=row("Film","https://example.org/watch/one",
            thumbnail="https://example.org/img.jpg",provider="Archive")
        result=harvest(["film"],providers={"archive":lambda *args:([candidate],False)},
            opener=MagicMock(),sleeper=lambda _:None)
        self.assertEqual(validate_bundle(result),[])

    def test_no_unbounded_requests(self):
        with self.assertRaises(ValueError):
            harvest(["film"],pages=6)
