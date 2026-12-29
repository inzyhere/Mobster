import unittest
from unittest.mock import MagicMock, patch

from backend.mobster.video_frontier import claim, enqueue_indexed
from backend.mobster.video_search import document_page, rank, row
from backend.mobster.video_wikimedia import parse_pages, search, file_title
from backend.mobster.video_query_expansion import expanded_match
from backend.mobster.video_discovery_providers import providers
from backend.mobster.video_demand import Discovery


def commons_page(**changes):
    page=dict(pageid=123,ns=6,title="File:James Webb telescope documentary.webm",
              videoinfo=[dict(mediatype="VIDEO", mime="video/webm",width=640,height=360,
                              thumburl="https://upload.wikimedia.org/wikipedia/commons/thumb/1/12/item.webm/poster.jpg",
                              url="https://upload.wikimedia.org/wikipedia/commons/1/12/item.webm")])
    page.update(changes)
    return page


class GlobalImprovementTests(unittest.TestCase):
    def test_origin_turn_within_same_priority_and_existing_locks(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=None
        with patch.dict("os.environ", {"MOBSTER_FAIR_WATCH_SCHEDULER":"true"}):
            self.assertIsNone(claim(db,public_metadata=True))
        sql=cur.execute.call_args.args[0]
        self.assertIn("FOR UPDATE OF s,j SKIP LOCKED",sql)
        self.assertIn("s.watch_after<=now()",sql)
        self.assertLess(sql.index("WHEN live.polling THEN"),sql.index("s.watch_after ASC"))
        self.assertLess(sql.index("s.watch_after ASC"),sql.index("j.due - j.priority"))
        with patch.dict("os.environ", {"MOBSTER_FAIR_WATCH_SCHEDULER":"false"}):
            claim(db,public_metadata=True)
        self.assertNotIn("s.watch_after ASC",cur.execute.call_args.args[0])

    def test_legacy_revalidation_is_only_enqueue_with_policy(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[("https://a.example.org/watch/one","https://a.example.org","legacy"),
                                  ("https://b.example.org/watch/two","https://b.example.org","legacy")]
        with patch("backend.mobster.video_frontier.enqueue",return_value=2) as enqueue:
            self.assertEqual(enqueue_indexed(db,public_metadata=True),2)
            enqueue.assert_called_once_with(db,["https://a.example.org/watch/one","https://b.example.org/watch/two"],1,metadata_evidence=True)
        sql, args = cur.execute.call_args.args
        self.assertEqual(args,(True,))
        self.assertIn("r.classification IN ('blocked','restricted')",sql)
        self.assertIn("NOT EXISTS (SELECT 1 FROM mobster_video_watch_job",sql)
        self.assertIn("ORDER BY pos,jobs,origin",sql)
        self.assertIn("GROUP BY origin",sql)
        self.assertNotIn("CROSS JOIN LATERAL",sql)
        self.assertNotIn("UPDATE mobster_video_search_document",sql)

    def test_unused_provider_reservation_only_refunds_exact_unstarted_ticket(self):
        from backend.mobster.video_demand import reserve, refund_unstarted
        from backend.mobster.video_discovery_providers import Provider
        from datetime import datetime, timezone
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        stamp=datetime(2026,12,29,tzinfo=timezone.utc)
        provider=Provider("web",lambda _: [],60,web_hints=True)
        cur.fetchone.return_value=(stamp,)
        self.assertEqual(reserve(db,provider,ticket=True),stamp)
        self.assertTrue(reserve(db,provider))
        refund_unstarted(db,[(provider,stamp)])
        sql,args=cur.execute.call_args.args
        self.assertIn("next_at=%s AND failures=0",sql)
        self.assertEqual(args,("web",stamp))
        self.assertNotIn("failures=",sql.split("WHERE")[0])
        cur.fetchone.return_value=None
        self.assertIsNone(reserve(db,provider,ticket=True))

    def test_dispatch_refunds_saturated_provider_without_touching_started_call(self):
        from backend.mobster.video_discovery_providers import Provider
        from concurrent.futures import Future
        db=MagicMock()
        from contextlib import nullcontext
        p1=Provider("catalogue",lambda _:[],15)
        p2=Provider("web",lambda _:[],60,web_hints=True)
        service=Discovery(lambda:nullcontext(db),b'x'*32, [p1,p2])
        self.addCleanup(service.close)
        live=Future()
        with patch.object(service,"reserve_inputs",return_value=[(p1,"a"),(p2,"b")]), \
                patch.object(service,"_submit_network",side_effect=[live,None]), \
                patch("backend.mobster.video_demand.refund_unstarted") as refund:
            self.assertEqual(service._dispatch_inputs(b'k',"generation","telescope"),{live:p2})
            refund.assert_called_once_with(db,[(p1,"a")])

    def test_wikimedia_publisher_metadata_has_no_stream_url(self):
        rows=parse_pages({"query":{"pages":[commons_page()]}})
        self.assertEqual(len(rows),1)
        hit=rows[0]
        self.assertFalse(document_page(hit["url"]))
        self.assertEqual(hit["_commons_record"][4],"James Webb telescope documentary")
        self.assertNotIn("https://upload.wikimedia.org/wikipedia/commons/1/12/item.webm",repr(hit))
        self.assertEqual(hit["playback_policy"],"source_page_only")
        verified=rank("James Webb telescope documentary",rows)
        self.assertEqual(len(verified),1)
        self.assertNotIn("_commons_record",verified[0])
        self.assertIsNone(hit["published_at"])

    def test_wikimedia_rejects_articles_audio_and_untrusted_urls(self):
        for p in (commons_page(ns=0),commons_page(title="File:lecture.ogg"),
                  commons_page(title="File:../lecture.webm"),commons_page(redirect=True),
                  commons_page(videoinfo=[dict(mediatype="AUDIO",mime="audio/ogg",width=1,height=1)]),
                  commons_page(videoinfo=[dict(mediatype="VIDEO",mime="video/webm",width=320,height=180,thumburl="https://evil.example.org/a.jpg")])):
            self.assertEqual(parse_pages({"query":{"pages":[p]}}),[])
        self.assertTrue(document_page("https://commons.wikimedia.org/wiki/Main_Page"))
        self.assertTrue(document_page("https://commons.wikimedia.org/wiki/File:wave.mp3"))
        self.assertIsNone(file_title("https://commons.wikimedia.org/wiki/File:x.webm?token=secret"))
        self.assertIsNone(file_title("https://commons.wikimedia.org.evil.org/wiki/File:x.webm"))

    def test_wikimedia_maxlag_fails_existing_backoff_not_silent_empty(self):
        with self.assertRaises(ValueError):
            parse_pages({"error":{"code":"maxlag"}})
        calls=[]
        def request(url,headers,**opts):
            calls.append((url,headers,opts))
            return {"query":{"pages":[commons_page()]}}
        self.assertEqual(len(search("james webb telescope",requester=request)),1)
        self.assertIn("maxlag=5",calls[0][0])
        self.assertIn("filetype%3Avideo",calls[0][0])
        self.assertIn("https://mobster.online/",calls[0][1]["User-Agent"])
        self.assertEqual(search("my password",requester=request),[])
        self.assertEqual(len(calls),1)

    def test_provider_grant_and_strict_view_isolation(self):
        with patch.dict("os.environ", {"MOBSTER_FREE_URL_DISCOVERY":"wikimedia",
                "MOBSTER_WEB_STRICT_ADMISSION":"false","MOBSTER_WIKIMEDIA_DISCOVERY_ENABLED":"false"},clear=False):
            self.assertIn("wikimedia",[p.name for p in providers(public_index=True)])
            self.assertNotIn("wikimedia",[p.name for p in providers(public_index=False)])
        with patch.dict("os.environ", {"MOBSTER_FREE_URL_DISCOVERY":"wikimedia","MOBSTER_WEB_STRICT_ADMISSION":"true"}):
            self.assertNotIn("wikimedia",[p.name for p in providers(public_index=True)])

    def test_local_multilingual_aliases_keep_other_subjects(self):
        self.assertTrue(expanded_match(["travel","historical","marathi"],["प्रवास","ऐतिहासिक","मराठी"]))
        self.assertTrue(expanded_match(["javascript","lesson","hindi"],["javascript","seekhe","हिंदी"]))
        self.assertFalse(expanded_match(["java","lesson","hindi"],["javascript","seekhe","हिंदी"]))
        self.assertFalse(expanded_match(["travel","nanded"],["यात्रा","mumbai"]))

    def test_yt_dlp_export_supplies_only_watch_hints_never_streams(self):
        import json
        from backend.mobster.video_tool_metadata import parse_hints, schedule
        data={"entries":[
            {"webpage_url":"https://media.example.org/watch/clip", "title":"Authorized demo",
             "availability":"public", "url":"https://private.cdn.example.org/token.mp4",
             "formats":[{"url":"https://cdn.example.org/manifest.m3u8"}]},
            {"url":"https://another.example.org/watch/no-page","title":"No webpage"},
            {"webpage_url":"https://127.0.0.1/watch/internal","title":"Internal"},
            {"webpage_url":"https://media.example.org/watch/private","title":"Private","availability":"private"}]}
        hints=parse_hints(json.dumps(data).encode())
        self.assertEqual(hints,{"https://media.example.org/watch/clip":"Authorized demo"})
        with patch("backend.mobster.video_crawl_runner.nominate_open_web") as nominate, \
                patch("backend.mobster.video_frontier.enqueue",return_value=1) as enqueue, \
                patch("backend.mobster.video_frontier.enqueue_metadata_only",return_value=0):
            db=MagicMock()
            self.assertEqual(schedule(db,hints),1)
            nominate.assert_called_once_with(db,list(hints))
            enqueue.assert_called_once_with(db,list(hints),0,hint_titles=hints)


if __name__=="__main__":
    unittest.main()
