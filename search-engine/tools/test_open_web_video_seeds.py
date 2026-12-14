import tempfile
from pathlib import Path
import unittest
from types import SimpleNamespace
from open_web_video_seeds import export_candidates, select_candidates, select_candidates_cli

try:
    import duckdb
except ImportError:
    duckdb = None


class OpenWebSeedsTests(unittest.TestCase):
    def test_output_dedup_and_no_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)/"seeds.txt"
            a = "https://example.org/video/1"
            report = export_candidates([(a,"example.org"),(a,"example.org"),
                ("https://user:secret@example.org/video/2","example.org")], output)
            self.assertEqual(output.read_text(), a+"\n")
            self.assertEqual(report["candidate_urls"],1)
            self.assertFalse(report["indexed"])
            with self.assertRaises(FileExistsError):
                export_candidates([],output)

    @unittest.skipIf(duckdb is None, "optional DuckDB not installed")
    def test_balanced_registered_domains_and_document_filter(self):
        with tempfile.TemporaryDirectory() as tmp, duckdb.connect() as db:
            file = Path(tmp)/"index.parquet"
            db.execute("""CREATE TABLE captures(url VARCHAR,url_host_registered_domain VARCHAR,
                fetch_time TIMESTAMP,fetch_status INTEGER,content_mime_type VARCHAR,
                url_protocol VARCHAR,url_path VARCHAR,url_query VARCHAR)""")
            for domain, path in [("one.org","/video/1"),("one.org","/video/2"),
                                 ("two.org","/watch/3"),("three.org","/blog/video/4"),
                                 ("four.org","/collections/shorts/products/item"),
                                 ("five.org","/podcast/episode/1"),
                                 ("six.org","/videos/category/page/2"),
                                 ("seven.org","/w/index.php/Person"),
                                 ("adult.example","/video/1")]:
                db.execute("INSERT INTO captures VALUES (?, ?, now(),200,'text/html','https',?,NULL)",
                           ["https://"+domain+path,domain,path])
            db.execute("COPY captures TO '"+str(file).replace("'","''")+"' (FORMAT PARQUET)")
            rows = select_candidates(db,[file],10,1)
            self.assertEqual({domain for _,domain in rows},{"one.org","two.org"})
            self.assertEqual(len(rows),2)

    def test_cli_uses_same_query_and_escapes_paths(self):
        def run(args,**kwargs):
            self.assertIn("-batch",args)
            self.assertIn("-bail",args)
            self.assertIn("read_parquet(['/tmp/a''b.parquet'])",kwargs["input"])
            self.assertIn("SET threads=2",kwargs["input"])
            self.assertIn("slot<=3",kwargs["input"])
            return SimpleNamespace(stdout='url,domain\nhttps://one.org/video/1,one.org\n')
        self.assertEqual(select_candidates_cli("duckdb",[Path("/tmp/a'b.parquet")],10,3,run=run),
                         [("https://one.org/video/1","one.org")])

    def test_encoded_navigation_is_rejected_at_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/"seeds.txt"
            report=export_candidates([
                ("https://example.org/video/1","example.org"),
                ("https://example.org/%63ategory/video/2","example.org"),
                ("https://adult.example/video/3","adult.example")],output)
            self.assertEqual(report["candidate_urls"],1)
            self.assertTrue(report["publisher_review_required"])
