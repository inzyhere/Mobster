from contextlib import closing
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from video_ingestion import inventory, select, frontier_status, ingest


class VideoIngestionTests(unittest.TestCase):
    def test_exact_host_scope(self):
        urls = ["https://example.org/watch/1","https://example.org/watch/1",
                "https://www.example.org/watch/2","https://example.org.evil.org/watch/3",
                "https://user@example.org/watch/4","http://example.org/watch/5"]
        self.assertEqual(inventory(urls)["example.org"],1)
        self.assertEqual(select(urls,{"example.org"}),[urls[0]])

    def test_navigation_not_selected_for_crawl(self):
        urls=["https://example.org/search/videos/a?search_query=Beach",
              "https://example.org/video/hashtags/Classical",
              "https://example.org/video/a?page=3",
              "https://example.org/watch?v=abc"]
        self.assertEqual(select(urls,{"example.org"}),[urls[-1]])

    def test_scope_and_resume_status(self):
        with TemporaryDirectory() as tmp:
            data=Path(tmp)
            with closing(sqlite3.connect(data/"frontier.sqlite")) as db, db:
                db.execute("CREATE TABLE frontier(host,depth,state,next_fetch_at,lease_until,url TEXT DEFAULT '',completed_at INTEGER)")
                db.execute("CREATE TABLE origin_schedule(host,next_allowed_at)")
                db.executemany("INSERT INTO frontier(host,depth,state,next_fetch_at,lease_until) VALUES(?,?,?,?,?)",[
                    ("example.org",0,"queued",10,None),
                    ("example.org",0,"queued",1000,None),
                    ("example.org",0,"done",0,None),
                    ("other.org",1,"queued",0,None)])
            self.assertEqual(frontier_status(data,{"example.org"},now=20),
                             dict(ready=1,pending=2,done=1,failed=0))
            with self.assertRaises(ValueError): frontier_status(data,{"other.org"},now=20)
            with closing(sqlite3.connect(data/"frontier.sqlite")) as db, db:
                db.execute("INSERT INTO origin_schedule VALUES('example.org',100)")
            self.assertEqual(frontier_status(data,{"example.org"},now=20)["ready"],0)

    def test_rounds_stop_when_no_ready_work(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            calls=[]
            def run(binary,data,seeds,target,pages,**kwargs):
                calls.append((seeds.read_text(), kwargs))
                return {"snapshot":str(target),"database_applied":False}
            with patch("video_ingestion.frontier_status",return_value=dict(ready=0)):
                with patch("video_ingestion.shutil.disk_usage") as disk:
                    disk.return_value.free=2*1024**3
                    ingest(root/"node",root/"data",root/"exports",
                           ["https://example.org/watch/1"],{"example.org"},run=run)
            self.assertEqual(len(calls),1)
            self.assertTrue(calls[0][1]["seed_only"])


    def test_idle_frontier_reports_stale_reviewed_pages_due_for_recrawl(self):
        from video_ingestion import RECRAWL_AGE_SECONDS
        with TemporaryDirectory() as tmp:
            data=Path(tmp)
            now=2*RECRAWL_AGE_SECONDS
            cutoff=now-RECRAWL_AGE_SECONDS
            with closing(sqlite3.connect(data/"frontier.sqlite")) as db, db:
                db.execute("CREATE TABLE frontier(host,depth,state,next_fetch_at,lease_until,url,completed_at)")
                db.execute("CREATE TABLE origin_schedule(host,next_allowed_at)")
                db.executemany("INSERT INTO frontier VALUES(?,?,?,?,?,?,?)",[
                    ("example.org",0,"done",0,None,"https://example.org/w/stale",cutoff),
                    ("example.org",0,"done",0,None,"https://example.org/w/fresh",cutoff+1),
                    ("example.org",0,"done",0,None,"https://example.org/w/unknown",None),
                    ("other.org",1,"done",0,None,"https://other.org/w/unreviewed",cutoff)])
            self.assertEqual(frontier_status(data,{"example.org"},now=now),
                             dict(ready=1,pending=0,done=3,failed=0))
            with closing(sqlite3.connect(data/"frontier.sqlite")) as db, db:
                db.execute("INSERT INTO origin_schedule VALUES('example.org',?)",(now+1,))
            self.assertEqual(frontier_status(data,{"example.org"},now=now)["ready"],0)
