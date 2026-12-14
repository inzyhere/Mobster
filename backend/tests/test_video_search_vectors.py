import json
import unittest
from unittest.mock import MagicMock,patch
from backend.mobster.video_search_vectors import recall,refresh_batch
from backend.mobster.search_gateway import SearchGateway
from backend.mobster.video_search import row

class VideoSearchVectorsTests(unittest.TestCase):
    def test_episode_does_not_use_approximate_recall(self):
        db=MagicMock()
        self.assertEqual(recall(db,"Suits S01E06",0,10),([],False))
        db.cursor.assert_not_called()

    def test_relevance_gate_and_video_admission(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[
            ("camera tutorial","https://example.org/watch/1",None,100,None),
            ("random unrelated","https://example.org/watch/2",None,100,None),
            ("camera blog","https://example.org/blog/3",None,100,None)]
        results,more=recall(db,"camera",0,3)
        self.assertEqual([r["url"] for r in results],["https://example.org/watch/1"])
        sql,params=cur.execute.call_args.args
        self.assertIn("admission_kind='primary_watch'",sql)
        self.assertIn("d.title=v.source_title",sql)
        self.assertFalse(more)

    def test_refresh_rechecks_current_title_and_admission(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[("key","camera tutorial")]
        cur.rowcount=1
        self.assertEqual(refresh_batch(db,limit=1)["next_after_key"],"key")
        sql,params=cur.execute.call_args.args
        self.assertIn("title=%s AND admission_kind='primary_watch'",sql)
        self.assertEqual(params[-2:],("key","camera tutorial"))

    def test_vector_lane_default_off_and_opt_in(self):
        for enabled in (False,True):
            gateway=SearchGateway(MagicMock(),enabled=True,rust_enabled=False,
                index_connection_factory=MagicMock(),vector_enabled=enabled)
            with patch("backend.mobster.search_gateway.gather",return_value=({"index":([],False)},[])) as gather:
                gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET",
                         "QUERY_STRING":"q=camera&limit=10"},MagicMock())
            self.assertEqual([name for name,_ in gather.call_args.args[0]],
                             ["index","vector"] if enabled else ["index"])
