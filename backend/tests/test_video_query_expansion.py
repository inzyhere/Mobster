import unittest
from unittest.mock import MagicMock
from backend.mobster.video_query_expansion import variants,expanded_match
from backend.mobster.video_search import row,rank
from backend.mobster.video_index import search_index


class VideoQueryExpansionTests(unittest.TestCase):
    def test_complete_concept_and_name_preservation(self):
        self.assertTrue(expanded_match(["cricket","india"],["क्रिकेट","india"]))
        self.assertFalse(expanded_match(["cricket","india"],["क्रिकेट","pakistan"]))
        self.assertEqual(variants(["suits","6"]),[("suits","6")])
        self.assertLessEqual(len(variants(["music","science","cricket","football"])),8)

    def test_exact_matches_precede_translated_matches(self):
        exact=row("cricket india","https://example.org/watch/1",provider="Index")
        translated=row("क्रिकेट india","https://example.org/watch/2",provider="Index")
        unrelated=row("क्रिकेट pakistan","https://example.org/watch/3",provider="Index")
        self.assertEqual([r["url"] for r in rank("cricket india",[translated,unrelated,exact])],
                         [exact["url"],translated["url"]])

    def test_episode_queries_do_not_expand(self):
        candidate=row("क्रिकेट S01E06","https://example.org/watch/2",provider="Index")
        self.assertEqual(rank("cricket S01E06",[candidate]),[])

    def test_index_expands_bound_query_before_pagination(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[]
        search_index(db,"cricket india",0,10)
        sql,params=cur.execute.call_args.args
        self.assertIn("admission_kind='primary_watch'",sql)
        self.assertIn("क्रिकेट india",params)
        self.assertNotIn("क्रिकेट",sql)
        self.assertEqual(params[-2:],(11,0))
