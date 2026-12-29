import unittest
from unittest.mock import MagicMock,patch
from backend.mobster.video_crawl_runner import normalize_origin,claim,finish

class CrawlRunnerTests(unittest.TestCase):
    def test_origin_boundary(self):
        self.assertEqual(normalize_origin("https://example.org/"),"https://example.org")
        for url in ("https://example.org/path","https://127.0.0.1","http://example.org","https://example.org/?x=y"):
            with self.assertRaises(ValueError): normalize_origin(url)

    def test_claim_is_locked_and_bounded(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=("https://example.org",[],[],0)
        job=claim(db)
        self.assertEqual(job[0],"https://example.org")
        self.assertIn("FOR UPDATE SKIP LOCKED",cur.execute.call_args.args[0])

    def test_new_publisher_gets_finite_due_time_preference(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=None
        with patch.dict("os.environ",{"MOBSTER_SITEMAP_BREADTH_SCHEDULER":"true"}):
            self.assertIsNone(claim(db))
        sql=cur.execute.call_args.args[0]
        self.assertIn("next_due_at<=now()",sql)
        self.assertIn("watch_after<=now()",sql)
        self.assertIn("last_finished_at IS NULL",sql)
        self.assertIn("interval '12 hours'",sql)
        self.assertIn("FOR UPDATE SKIP LOCKED",sql)
        with patch.dict("os.environ",{"MOBSTER_SITEMAP_BREADTH_SCHEDULER":"false"}):
            claim(db)
        self.assertIn("ORDER BY next_due_at,origin",cur.execute.call_args.args[0])

    @patch("backend.mobster.video_crawl_runner.import_documents",return_value=0)
    def test_empty_complete_sitemap_pass_defers_only_its_next_crawl(self,importer):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=("https://example.org",)
        job=("https://example.org","token",[],[],0)
        with patch.dict("os.environ",{"MOBSTER_SITEMAP_BREADTH_SCHEDULER":"true"}):
            self.assertTrue(finish(db,job,[],[],[],None))
            self.assertEqual(cur.execute.call_args.args[1][3],259200)
            self.assertTrue(finish(db,job,[],["https://example.org/map.xml"],[],None))
            self.assertEqual(cur.execute.call_args.args[1][3],60)
            self.assertTrue(finish(db,("https://example.org","token",["a"],[],0),[],[],[],None))
            self.assertEqual(cur.execute.call_args.args[1][3],86400)
            self.assertTrue(finish(db,job,[],[],[],"publisher_unavailable"))
            self.assertEqual(cur.execute.call_args.args[1][3],86400)
        with patch.dict("os.environ",{"MOBSTER_SITEMAP_BREADTH_SCHEDULER":"false"}):
            self.assertTrue(finish(db,job,[],[],[],None))
            self.assertEqual(cur.execute.call_args.args[1][3],86400)

    @patch("backend.mobster.video_crawl_runner.import_documents")
    def test_expired_lease_cannot_write_index(self,importer):
        db=MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value=None
        self.assertFalse(finish(db,("https://example.org","token",[],[],0),[],[],[],None))
        importer.assert_not_called()

    @patch("backend.mobster.video_crawl_runner.import_documents",return_value=2)
    def test_failure_backoff_and_atomic_checkpoint(self,importer):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=("https://example.org",)
        job=("https://example.org","token",[],[],1)
        self.assertTrue(finish(db,job,[],["https://example.org/map.xml"],[],"sitemap_unavailable"))
        importer.assert_called_once_with(db,[])
        params=cur.execute.call_args.args[1]
        self.assertEqual(params[2:6],(2,600,"sitemap_unavailable",2))


    @patch("backend.mobster.video_frontier.enqueue",return_value=2)
    @patch("backend.mobster.video_crawl_runner.import_documents",return_value=0)
    def test_weak_sitemap_hints_are_queued_not_indexed(self,importer,enqueue):
        db=MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value=("https://example.org",)
        job=("https://example.org","token",[],[],0)
        one="https://example.org/watch/one"
        two="https://example.org/watch/two"
        self.assertTrue(finish(db,job,[],[],[],None,weak_candidates=[
            one,one,two,"https://other.org/watch/three",
            "https://example.org/videos","https://example.org/watch/private?token=x"]))
        importer.assert_called_once_with(db,[])
        enqueue.assert_called_once_with(db,[one,two],0)

    @patch("backend.mobster.video_frontier.enqueue")
    @patch("backend.mobster.video_crawl_runner.import_documents")
    def test_lost_lease_cannot_enqueue_ordinary_sitemap_hints(self,importer,enqueue):
        db=MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value=None
        self.assertFalse(finish(db,("https://example.org","token",[],[],0),[],[],[],None,
                                weak_candidates=["https://example.org/watch/one"]))
        importer.assert_not_called()
        enqueue.assert_not_called()
