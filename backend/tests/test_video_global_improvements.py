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

    def test_untried_live_html_priority_matches_active_public_window(self):
        from backend.mobster.video_frontier import pending_public_fallback,validation_delay
        fragment=pending_public_fallback()
        self.assertIn("d.expires_at",fragment)
        self.assertIn("j.outcome IS NULL",fragment)
        self.assertIn("j.lease_id IS NULL",fragment)
        self.assertNotIn("youtube",fragment)
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=None
        claim(db,public_metadata=True)
        sql=cur.execute.call_args.args[0]
        self.assertIn("live.polling IS FALSE AND j.priority>0 AND j.outcome IS NULL",sql)
        block=sql.split("WHEN live.polling IS FALSE",1)[1].split("THEN 2*j.priority-1",1)[0]
        self.assertNotIn("youtube",block)
        self.assertIn("s.watch_after<=now()",sql)
        self.assertIn("d.expires_at>now()",sql)
        cur.fetchone.return_value=(None,)
        self.assertEqual(validation_delay(db,60,public_metadata=True),60)
        self.assertIn(fragment,cur.execute.call_args.args[0])
        cur.fetchone.return_value=None
        claim(db,public_metadata=False)
        strict=cur.execute.call_args.args[0]
        block=strict.split("WHEN live.polling IS FALSE",1)[1].split("THEN 2*j.priority-1",1)[0]
        self.assertIn("youtube",block)

    def test_long_public_queries_and_safe_ambiguous_particles(self):
        from backend.mobster.video_discovery_providers import lookup_phrase
        public = (
            "nanded hazur sahib godavari ghat subah dhund me walking video",
            "js array map async await dala but promise ka array milra hai",
            "why moon looks bigger near horizn camra zoom vs real eyes",
            "पुरानी सिलाई मशीन में धागा नीचे उलझ जाता कैसे ठीक करें",
            "old 16mm footage typewriter keys striking paper macro",
            "வீட்டில் பழைய மர நாற்காலியை புதுப்பிக்கும் முறை",
            "how do migrating birds find direction during cloudy weather without visible stars?",
            "35mm film projector clattering gears inside cinema",
        )
        for phrase in public:
            with self.subTest(phrase=phrase):
                self.assertIsNotNone(lookup_phrase(phrase))
        self.assertEqual(lookup_phrase(public[0]),
            "nanded hazur sahib godavari ghat subah dhund walking video")
        for phrase in ("near me", "near my home", "near home video", "near-home video",
                       "mera ghar", "my password is 1234", "me phone number 16mm",
                       "https://example.org/video?", "alice@example.org!",
                       "id 16mm film", "room 16mm film", "person 123456 tutorial",
                       "give me private videos", "my 35mm family film",
                       "video near user 1234 review"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(lookup_phrase(phrase))
        self.assertIsNone(lookup_phrase("abcdefghij "*10))

    def test_colloquial_projection_preserves_topic_negation_and_original_rank(self):
        from backend.mobster.video_search import compact_provider_phrase,compact_intent_groups,rank
        from backend.mobster.video_index import search_index
        from backend.mobster.video_discovery_providers import lookup_phrase
        q="js array map async await dala but promise ka array milra hai"
        self.assertEqual(compact_provider_phrase(q),"javascript array map async await promise")
        self.assertEqual(compact_provider_phrase("kotlin callbackflow listener not unregister on activity rotation why"),
                         "kotlin callbackflow listener not unregister activity rotation")
        for strict in ("Suits season 1 episode 6", "full movie documentary about history of japan",
                       "old 16mm footage typewriter keys striking paper macro",
                       "Shah Rukh Khan"):
            self.assertEqual(compact_provider_phrase(strict),strict)
        self.assertIn("without",compact_provider_phrase("how do migrating birds find direction without stars"))
        candidate=row("JavaScript async await array map promise","https://media.example.org/watch/lesson",provider="fixture")
        wrong=row("JavaScript map array tutorial","https://media.example.org/watch/wrong",provider="fixture")
        ranked=rank(q,[wrong,candidate])
        self.assertEqual(ranked[0]["url"],candidate["url"])
        self.assertEqual(ranked[0]["relevance_tier"],32)
        self.assertNotIn(wrong["url"],[x["url"] for x in ranked if x["relevance_tier"]>=20])
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[]
        search_index(db,q,0,10,public_index=True)
        sql,args=cur.execute.call_args.args
        self.assertEqual(sql.count("%s"),len(args))
        self.assertIn("javascript",args)
        self.assertIn("title_tokens || to_tsvector",sql)
        self.assertIn("admission_kind='primary_watch'",sql)
        search_index(db,q,0,10,public_index=True,suggestions=True)
        self.assertNotIn("video_description",cur.execute.call_args.args[0])

    def test_long_typo_probe_keeps_literal_and_other_subjects(self):
        from backend.mobster.video_search import compact_intent_groups
        q="why moon looks bigger near horizn camra zoom vs real eyes"
        groups=compact_intent_groups(q)
        self.assertIn(("horizn","horizon"),groups)
        self.assertIn(("camra","camera"),groups)
        self.assertIn(("moon",),groups)
        self.assertIn(("zoom",),groups)
        holdout=compact_intent_groups("room acoustics micropone echo when empty concrete room")
        self.assertIn(("micropone","microphone"),holdout)
        self.assertIn(("acoustics",),holdout)
        # Unknown first subject and mixed-language terms remain literal.
        self.assertFalse(compact_intent_groups("Nanded historic footage"))
        self.assertFalse(compact_intent_groups("movie 2026 camra footage"))

    def test_catalogue_probe_retains_multiple_original_concepts_and_structured_intent(self):
        from backend.mobster.video_search import catalogue_probe_phrase,tokens
        q="saturn rings telescope backyard sky footage through amateur binoculars"
        shortened=catalogue_probe_phrase(q)
        self.assertGreaterEqual(len(tokens(shortened)),4)
        self.assertLessEqual(len(tokens(shortened)),6)
        self.assertTrue(set(tokens(shortened))<=set(tokens(q)))
        self.assertIn("saturn",tokens(shortened))
        for q in ("old 16mm camera footage typewriter keys macro",
                  "museum conservator old copper coin removing dirt without polishing",
                  "full tutorial on telescope eyepiece calibration for beginners",
                  "Suits season 1 episode 6",
                  "கிராமத்து பழைய கிணற்றில் தண்ணீர் எடுக்கும் முறை"):
            self.assertEqual(catalogue_probe_phrase(q),q)

    def test_long_catalogue_probe_not_sent_to_general_web_or_multiple_calls(self):
        from concurrent.futures import Future
        from contextlib import nullcontext
        from backend.mobster.video_discovery_providers import Provider
        from backend.mobster.video_search import catalogue_probe_phrase
        q="saturn rings telescope backyard sky footage through amateur binoculars"
        seen=[]
        archive=Provider("archive",lambda phrase:seen.append(("archive",phrase)) or [],15)
        web=Provider("firecrawl",lambda phrase:seen.append(("firecrawl",phrase)) or [],60,web_hints=True)
        service=Discovery(lambda:nullcontext(MagicMock()),b"x"*32,[archive,web],public_index=True)
        self.addCleanup(service.close)
        def run(op):
            task=Future();task.set_result(op());return task
        with patch.object(service,"reserve_inputs",return_value=[(archive,"a"),(web,"b")]), \
                patch.object(service,"_submit_network",side_effect=run) as submit:
            self.assertEqual(len(service._dispatch_inputs(b"k","g",q)),2)
            self.assertEqual(submit.call_count,2)
        self.assertEqual(seen,[("firecrawl",q),("archive",catalogue_probe_phrase(q))])

    def test_public_dispatch_buffers_four_without_increasing_worker_threads(self):
        from concurrent.futures import Future
        from contextlib import nullcontext
        service=Discovery(lambda:nullcontext(MagicMock()),b"x"*32,[],public_index=True)
        self.addCleanup(service.close)
        self.assertEqual(service.workers._max_workers,2)
        futures=[Future() for _ in range(6)]
        with patch.object(service.workers,"submit",side_effect=futures) as submit, \
             patch.object(service,"done") as done:
            for i in range(6):
                self.assertIs(service.dispatch((i,"g","public phrase")),futures[i])
            self.assertIsNone(service.dispatch((6,"g","public phrase")))
            self.assertEqual(submit.call_count,6)
            done.assert_called_once_with(6,"g","unavailable")
            futures[0].set_result(None)
            submit.side_effect=[Future()]
            self.assertIsNotNone(service.dispatch((7,"g","public phrase")))

    def test_queued_expired_demand_does_not_reserve_or_call_provider(self):
        from contextlib import nullcontext
        from backend.mobster.video_discovery_providers import Provider
        db=MagicMock()
        db.execute.return_value.fetchone.return_value=None
        service=Discovery(lambda:nullcontext(db),b"x"*32,
                          [Provider("web",lambda _:[],60,web_hints=True)],public_index=True)
        self.addCleanup(service.close)
        with patch("backend.mobster.video_demand.reserve") as reserve:
            self.assertEqual(service.reserve_inputs(b"expired","old",tickets=True),[])
            reserve.assert_not_called()
        self.assertIn("expires_at>clock_timestamp()",db.execute.call_args.args[0])

    def test_public_related_recall_preserves_whole_subject_and_full_match_priority(self):
        from backend.mobster.video_search import related_subject_groups, rank_discoveries
        from backend.mobster.video_index import search_index
        q="James Webb telescope documentary"
        self.assertEqual(related_subject_groups(q),(("james",),("webb",),("telescope",)))
        for strict in ("James Webb telescope documentary 2026","Suits season 1 episode 6 documentary",
                       "full James Webb documentary","documentary","James documentary",
                       "James Webb documentary travel","James Webb interview"):
            self.assertEqual(related_subject_groups(strict),())
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[
            ("James Webb Telescope Documentary","https://a.example.org/watch/one","https://a.example.org/poster.jpg",1800,None),
            ("James Webb Space Telescope lecture","https://b.example.org/watch/two","https://b.example.org/poster.jpg",2600,None)]
        results,more=search_index(db,q,0,10,public_index=True)
        sql,args=cur.execute.call_args.args
        self.assertEqual(sql.count("%s"),len(args))
        self.assertIn("OR title_tokens @@ (",sql)
        self.assertIn("admission_kind='primary_watch'",sql)
        self.assertIn("observed_at >= now()-interval '30 days'",sql)
        self.assertEqual(args[-2:],(11,0))
        ranked=rank(q,results)
        self.assertEqual(len(ranked),2)
        self.assertGreater(ranked[0]["relevance_tier"],ranked[1]["relevance_tier"])
        self.assertEqual(ranked[1]["relevance_tier"],18)
        self.assertEqual(len(rank_discoveries(q,results)),1)
        search_index(db,q,0,10,public_index=True,suggestions=True)
        self.assertNotIn("video_description",cur.execute.call_args.args[0])

    def test_public_live_headroom_counts_unfinished_not_historical_rows(self):
        from backend.mobster.video_frontier import public_live_headroom
        cur=MagicMock()
        cur.fetchall.return_value=[("https://a.example.org",1290)]
        cur.fetchone.side_effect=[(True,),(9,)]
        limits,remaining=public_live_headroom(cur,{"https://a.example.org"})
        self.assertEqual(limits,{"https://a.example.org":710})
        self.assertEqual(remaining,9)
        query=cur.execute.call_args_list[0].args[0]
        self.assertIn("HAVING count(*)>=2000",query)
        self.assertIn("outcome IS NULL OR outcome='retry'",query)
        self.assertIn("pg_try_advisory_xact_lock",cur.execute.call_args_list[1].args[0])
        cur.reset_mock()
        cur.fetchall.return_value=[]
        self.assertEqual(public_live_headroom(cur,{"https://a.example.org"}),({},0))
        self.assertEqual(cur.execute.call_count,1)
        cur.reset_mock()
        cur.fetchall.return_value=[("https://a.example.org",3)]
        cur.fetchone.side_effect=[(False,)]
        self.assertEqual(public_live_headroom(cur,{"https://a.example.org"}),({},0))
        self.assertEqual(cur.execute.call_count,2)

    def test_overflow_only_for_live_public_demand_and_attempt_budget(self):
        from backend.mobster.video_frontier import enqueue
        origin="https://a.example.org"
        urls=[origin+"/watch/"+str(i) for i in range(3)]
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.side_effect=[[(origin,)],[]]
        cur.fetchone.side_effect=[(urls[0],),(urls[1],),None]
        with patch.dict("os.environ",{"MOBSTER_PUBLIC_LIVE_QUEUE_OVERFLOW":"true"}), \
                patch("backend.mobster.video_frontier.public_live_headroom",return_value=({origin:10},2)) as headroom:
            self.assertEqual(enqueue(db,urls,2,b"fp",live_expansion=True),2)
            headroom.assert_called_once_with(cur,{origin})
        inserts=[x.args for x in cur.execute.call_args_list
                 if 'INSERT INTO mobster_video_watch_job(watch_url' in x.args[0]]
        self.assertEqual([x[1][5] for x in inserts],[True,True,False])
        self.assertTrue(all("OR %s OR EXISTS" in i[0] for i in inserts))
        # Existing checks and normal cap remain; no bulk admission or deletion.
        self.assertTrue(all("due<=statement_timestamp()" in i[0] for i in inserts))
        cur.reset_mock()
        cur.fetchall.side_effect=[[(origin,)],[]]
        cur.fetchone.side_effect=[None,None,None]
        with patch("backend.mobster.video_frontier.public_live_headroom") as headroom:
            enqueue(db,urls,1,live_expansion=True)
            headroom.assert_not_called()
        cur.reset_mock()
        cur.fetchall.side_effect=[[(origin,)],[]]
        cur.fetchone.side_effect=[None,None,None]
        with patch.dict("os.environ",{"MOBSTER_PUBLIC_LIVE_QUEUE_OVERFLOW":"false"}), \
                patch("backend.mobster.video_frontier.public_live_headroom") as headroom:
            enqueue(db,urls,2,b"fp",live_expansion=True)
            headroom.assert_not_called()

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

    def test_optional_tavily_lane_requires_explicit_public_grant_and_existing_key(self):
        environment={"MOBSTER_TAVILY_FREE_DISCOVERY_ENABLED":"true",
                     "MOBSTER_TAVILY_API_KEY":"fixture",
                     "MOBSTER_WEB_STRICT_ADMISSION":"false",
                     "MOBSTER_FREE_URL_DISCOVERY":"freeserp"}
        with patch.dict("os.environ",environment,clear=True):
            configured=list(providers(public_index=True))
            names=[p.name for p in configured]
            self.assertIn("tavily",names)
            self.assertLess(names.index("tavily"),names.index("freeserp"))
            self.assertEqual(next(p.interval for p in configured if p.name=="tavily"),3600)
            self.assertNotIn("tavily",[p.name for p in providers(public_index=False)])
        with patch.dict("os.environ",{**environment,"MOBSTER_TAVILY_API_KEY":""},clear=True):
            self.assertNotIn("tavily",[p.name for p in providers(public_index=True)])
        with patch.dict("os.environ",{**environment,"MOBSTER_WEB_STRICT_ADMISSION":"true"},clear=True):
            self.assertNotIn("tavily",[p.name for p in providers(public_index=True)])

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
