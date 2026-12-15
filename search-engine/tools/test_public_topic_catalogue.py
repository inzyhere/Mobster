import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock

from mobster.video_discovery_topics import public_topic, record_gap
from mobster.video_sitemap_crawler import PublisherHTTPError
from public_topic_catalogue import discover_topics, acknowledge_topics, request_page, ORIGIN


class PublicTopicTests(unittest.TestCase):
    def test_only_exact_public_topics_enter_aggregate(self):
        self.assertEqual(public_topic("kahani"), "story")
        self.assertEqual(public_topic("संगीत"), "music")
        for text in ("private email@example.org", "cricket india", "my history", "1234"):
            self.assertIsNone(public_topic(text))
        db=MagicMock()
        self.assertFalse(record_gap(db,"private account query",0))
        self.assertFalse(record_gap(db,"cricket",3))
        db.transaction.assert_not_called()
        self.assertTrue(record_gap(db,"क्रिकेट",0))
        cur=db.cursor.return_value.__enter__.return_value
        self.assertEqual(cur.execute.call_args.args[1],("cricket",))

    def test_catalogue_uses_public_metadata_and_robots_only(self):
        calls=[]
        def fetch(url,origin,limit,**kwargs):
            calls.append(url)
            if url.endswith("robots.txt"):
                return b"User-agent: *\nDisallow: /details/private\n"
            return json.dumps({"response":{"numFound":31,"docs":[
                {"identifier":"valid_video","mediatype":"movies"},
                {"identifier":"private","mediatype":"movies"},
                {"identifier":"../invalid","mediatype":"movies"},
                {"identifier":"text","mediatype":"texts"}]}}).encode()
        self.assertEqual(request_page("cricket",1,fetcher=fetch,sleep=lambda _:None),
                         ([ORIGIN+"/details/valid_video"],True))
        self.assertIn("title:cricket",calls[-1])
        with self.assertRaises(ValueError):
            request_page("arbitrary private query",1,fetcher=fetch)

    def test_durable_pending_ack_and_fair_priority(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"topics.json"
            calls=[]
            def request(topic,page):
                calls.append((topic,page))
                return [ORIGIN+"/details/"+topic],True
            opts=dict(request=request,priorities=lambda _:["cricket"])
            first=discover_topics(path,now=100,**opts)
            self.assertEqual(calls,[("music",1)])
            self.assertEqual(discover_topics(path,now=2000,**opts),first)
            acknowledge_topics(path,set(first))
            self.assertEqual(discover_topics(path,now=101,**opts),[])
            second=discover_topics(path,now=2000,**opts)
            self.assertEqual(calls[-1],("cricket",1))
            acknowledge_topics(path,set(second))
            discover_topics(path,now=4000,**opts)
            self.assertEqual(calls[-1],("football",1))

    def test_upstream_backoff_is_global(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"topics.json"
            request=MagicMock(side_effect=PublisherHTTPError(429,retry_after="172800"))
            self.assertEqual(discover_topics(path,now=100,request=request),[])
            self.assertEqual(discover_topics(path,now=2000,request=request),[])
            request.assert_called_once()
            self.assertEqual(json.loads(path.read_text())["next_due"],172900)
