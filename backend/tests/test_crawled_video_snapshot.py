import json
import unittest
from datetime import datetime,timezone,timedelta
from backend.mobster.crawled_video_snapshot import parse_snapshot

class CrawlProjectionTests(unittest.TestCase):
    def test_actual_observation_time_and_filter(self):
        now=datetime(2026,12,14,tzinfo=timezone.utc)
        base={"url":"https://example.org/watch/one","fetchedUrl":"https://example.org/watch/one",
              "title":"Video","thumbnail":"https://example.org/image.jpg","duration":"PT1M",
              "publishedAt":"","observedAt":int((now-timedelta(days=1)).timestamp())}
        records=[base,dict(base,url="https://other.org/watch/one"),
                 dict(base,url="https://example.org/articles/video/one"),
                 dict(base,url="https://example.org/watch/old",observedAt=1)]
        docs=parse_snapshot(json.dumps({"version":1,"kind":"crawler_video_snapshot","admission":"primary-video-v1","records":records}).encode(),now)
        self.assertEqual(len(docs),1)
        self.assertEqual(docs[0][-1],now-timedelta(days=1))
        self.assertEqual(docs[0][6],60)

    def test_legacy_snapshot_rejected(self):
        with self.assertRaises(ValueError):
            parse_snapshot(json.dumps({"version":1,"kind":"crawler_video_snapshot","records":[]}).encode())
