import unittest
from unittest.mock import MagicMock
from backend.mobster.video_semantic_search import literal, recall
from backend.mobster.video_search import row, rank, identity

class SemanticTests(unittest.TestCase):
    def test_vector_validation(self):
        self.assertTrue(literal([1]+[0]*383).startswith("[1,"))
        with self.assertRaises(ValueError): literal([0]*384)
        with self.assertRaises(ValueError): literal([float("nan")]*384)

    def test_cross_language_lower_tier_and_episode_guard(self):
        en=row("Butter chicken recipe","https://example.org/watch/1",provider="Index")
        jp=row("バターチキンカレー","https://example.org/watch/2",provider="Index")
        self.assertEqual(len(rank("butter chicken",[jp])),0)
        self.assertEqual([r["url"] for r in rank("butter chicken",[jp,en],semantic_keys={identity(jp["url"])})],
                         [en["url"],jp["url"]])
        self.assertEqual(rank("Suits S01E06",[jp],semantic_keys={identity(jp["url"])}),[])

    def test_recall_threshold_and_admission(self):
        db=MagicMock(); encoder=MagicMock()
        encoder.model_id="model"; encoder.encode.return_value=["[1]"]
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[
            ("バターチキンカレー","https://example.org/watch/1","https://example.org/cover.jpg",None,None,0.91),
            ("Other","https://example.org/watch/2","https://example.org/cover.jpg",None,None,0.5)]
        results,_=recall(db,encoder,0.85,"butter chicken",0,2)
        self.assertEqual(len(results),1)
        self.assertIn("admission_kind='primary_watch'",cur.execute.call_args.args[0])
        self.assertEqual(recall(db,encoder,0.85,"Suits S01E06",0,2),([],False))
