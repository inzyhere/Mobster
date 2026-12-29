import json
import unittest
from unittest.mock import MagicMock,patch
from urllib.parse import urlencode
from backend.mobster.video_search_cursor import VideoSearchCursor,InvalidVideoCursor
from backend.mobster.search_gateway import SearchGateway

class VideoCursorTests(unittest.TestCase):
    def test_scope_tampering_and_expiry(self):
        now=[1000]
        codec=VideoSearchCursor(b"x"*32,clock=lambda:now[0])
        names=["rust","peertube"]
        scope=codec.scope("suits",20,names)
        state=codec.initial(names)
        token=codec.issue(scope,1,state)
        self.assertEqual(codec.resolve(token,scope,1,names),state)
        for bad_scope,bad_token in ((codec.scope("other",20,names),token),(scope,token[:-1]+("A" if token[-1]!="A" else "B"))):
            with self.assertRaises(InvalidVideoCursor): codec.resolve(bad_token,bad_scope,1,names)
        now[0]=2800
        with self.assertRaises(InvalidVideoCursor): codec.resolve(token,scope,1,names)

    def test_failed_lane_keeps_offset_and_stops_after_bounded_retries(self):
        state=VideoSearchCursor.initial(["index","archive"])
        for i in range(3):
            state=VideoSearchCursor.advance(state,{"index":([],True)})
            self.assertEqual(state["archive"][0],0)
            self.assertEqual(state["index"][0],i+1)
        self.assertEqual(state["archive"],[0,3,True])

    def test_gateway_cursor_bound_to_query_and_lane_state(self):
        gateway=SearchGateway(MagicMock(),enabled=True,cursor_secret=b"x"*32,
                              index_connection_factory=MagicMock())
        gateway.opener=MagicMock()
        response=gateway.opener.open.return_value.__enter__.return_value
        response.read.side_effect=[
            b'{"query":"suits","page":0,"has_more":true,"results":[]}',
            b'{"query":"suits","page":1,"has_more":false,"results":[]}',
        ]
        start=MagicMock()
        def request(query):
            body=gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET","QUERY_STRING":query},start)
            return json.loads(body[0])
        with patch("backend.mobster.video_index.search_index",
                   side_effect=[RuntimeError("index temporarily unavailable"),([],False)]) as durable:
            result=request("q=suits&kind=video&limit=20")
            self.assertEqual(start.call_args.args[0],"200 OK")
            self.assertTrue(result["has_more"])
            self.assertTrue(result["partial"])
            token=result["next_cursor"]
            codec=gateway.cursor_codec
            names=["index","rust"]
            self.assertEqual(codec.resolve(token,codec.scope("suits",20,names),1,names),
                {"index":[0,1,False],"rust":[1,0,False]})
            query=urlencode({"q":"different","kind":"video","limit":20,"page":1,"cursor":token})
            request(query)
            self.assertEqual(start.call_args.args[0],"400 Bad Request")
            self.assertEqual(durable.call_count,1)
            query=urlencode({"q":"suits","kind":"video","limit":20,"page":1,"cursor":token})
            second=request(query)
            self.assertEqual(start.call_args.args[0],"200 OK")
            self.assertFalse(second["has_more"])
            self.assertFalse(second["partial"])
            self.assertIsNone(second["next_cursor"])
            self.assertEqual([c.args[1:] for c in durable.call_args_list],
                             [("suits",0,10),("suits",0,10)])
            self.assertIn("page=1",gateway.opener.open.call_args.args[0].full_url)


    def test_v2_window_bounds_and_legacy_v1_compatibility(self):
        import base64
        from backend.mobster.video_search_cursor import MAX_CURSOR,MAX_SEEN
        codec=VideoSearchCursor(b"x"*32,clock=lambda:1000)
        names=["index","rust","vector","semantic"]
        scope=codec.scope("camera",20,names,owner="account-a")
        state=codec.initial(names)
        tags=[codec.fingerprint(scope,str(i)) for i in range(MAX_SEEN+20)]
        token=codec.issue(scope,1,state,seen=tags)
        self.assertLessEqual(len(token),MAX_CURSOR)
        self.assertEqual(codec.resolve_with_seen(token,scope,1,names),(state,tags[-MAX_SEEN:]))
        other=codec.scope("camera",20,names,owner="account-b")
        self.assertNotEqual(codec.fingerprint(scope,"id"),codec.fingerprint(other,"id"))
        with self.assertRaises(InvalidVideoCursor):
            codec.resolve_with_seen(token,other,1,names)
        raw=json.dumps([1,2800,scope,1,state],separators=(",",":"),sort_keys=True).encode()
        legacy=base64.urlsafe_b64encode(raw+codec._mac(raw)).decode().rstrip("=")
        self.assertEqual(codec.resolve_with_seen(legacy,scope,1,names),(state,[]))

    def test_live_overflow_cursor_fits_maximum_window_and_is_scoped(self):
        from backend.mobster.video_search_cursor import MAX_CURSOR, MAX_WINDOW, MAX_LIVE
        now=[1000000000]
        codec=VideoSearchCursor(b'x'*32,clock=lambda:now[0])
        names=['index','vector','semantic']
        scope=codec.scope('camera',20,names,owner='owner')
        state=codec.initial(names)
        tags=[codec.fingerprint(scope,str(i)) for i in range(MAX_WINDOW)]
        seen,remaining=tags[:-MAX_LIVE],tags[-MAX_LIVE:]
        token=codec.issue(scope,1,state,seen=seen,pending=remaining)
        self.assertLessEqual(len(token),MAX_CURSOR)
        self.assertRegex(token,r'^[A-Za-z0-9_-]+$')
        self.assertEqual(codec.resolve_window(token,scope,1,names),(state,seen,remaining))
        for invalid in (codec.scope('camera',20,names,owner='another'),
                        codec.scope('camera',10,names,owner='owner')):
            with self.assertRaises(InvalidVideoCursor):
                codec.resolve_window(token,invalid,1,names)
        now[0]+=1801
        with self.assertRaises(InvalidVideoCursor):
            codec.resolve_window(token,scope,1,names)

    def test_gateway_suppresses_cross_page_canonical_duplicates(self):
        from backend.mobster.video_search import row
        gateway=SearchGateway(MagicMock(),enabled=True,cursor_secret=b"x"*32)
        a=row("Camera review","https://youtu.be/abcdefghijk",provider="Index")
        alias=row("Camera review","https://www.youtube.com/watch?v=abcdefghijk",provider="Index")
        b=row("Camera tutorial","https://example.org/watch/b",provider="Index")
        start=MagicMock()
        def request(**params):
            return json.loads(gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET",
                                       "QUERY_STRING":urlencode(params)},start)[0])
        with patch("backend.mobster.search_gateway.gather",side_effect=[
                ({"rust":([a],True)},[]),({"rust":([alias],True)},[]),
                ({"rust":([b],False)},[])]):
            first=request(q="camera",limit=1)
            second=request(q="camera",limit=1,page=1,cursor=first["next_cursor"])
            self.assertEqual(second["results"][0]["url"],b["url"])
            self.assertEqual(second["duplicates_suppressed"],1)
            self.assertEqual(second["skipped_duplicate_windows"],1)
            self.assertFalse(second["has_more"])
            self.assertIsNone(second["next_cursor"])


    def test_duplicate_only_scan_has_bounded_work_and_retains_continuation(self):
        from backend.mobster.video_search import row
        gateway=SearchGateway(MagicMock(),enabled=True,cursor_secret=b"x"*32)
        item=row("Camera review","https://example.org/watch/a",provider="Index")
        start=MagicMock()
        def request(**params):
            return json.loads(gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET",
                                       "QUERY_STRING":urlencode(params)},start)[0])
        with patch("backend.mobster.search_gateway.gather",return_value=({"rust":([item],True)},[])) as gather:
            first=request(q="camera",limit=1)
            second=request(q="camera",limit=1,page=1,cursor=first["next_cursor"])
            self.assertEqual(gather.call_count,4)
            self.assertEqual(second["results"],[])
            self.assertEqual(second["duplicates_suppressed"],3)
            self.assertTrue(second["has_more"])
            codec=gateway.cursor_codec
            state=codec.resolve(second["next_cursor"],codec.scope("camera",1,["rust"]),2,["rust"])
            self.assertEqual(state["rust"][0],4)


    def test_filtered_empty_windows_continue_with_signed_offsets(self):
        from backend.mobster.video_search import row
        gateway=SearchGateway(MagicMock(),enabled=True,cursor_secret=b"x"*32)
        irrelevant=row("Cooking rice","https://example.org/watch/rice",provider="Index")
        relevant=row("Camera tutorial","https://example.org/watch/camera",provider="Index")
        with patch("backend.mobster.search_gateway.gather",side_effect=[
                ({"rust":([irrelevant],True)},[]),
                ({"rust":([],True)},[]),
                ({"rust":([relevant],True)},[])]) as gather:
            body=json.loads(gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET",
                "QUERY_STRING":"q=camera&limit=1"},MagicMock())[0])
        self.assertEqual(gather.call_count,3)
        self.assertEqual(body["results"][0]["url"],relevant["url"])
        self.assertEqual(body["skipped_empty_windows"],2)
        self.assertEqual(body["skipped_duplicate_windows"],0)
        codec=gateway.cursor_codec
        state=codec.resolve(body["next_cursor"],codec.scope("camera",1,["rust"]),1,["rust"])
        self.assertEqual(state["rust"][0],3)

    def test_legacy_offset_only_search_does_not_skip_windows(self):
        gateway=SearchGateway(MagicMock(),enabled=True)
        with patch("backend.mobster.search_gateway.gather",
                   return_value=({"rust":([],True)},[])) as gather:
            body=json.loads(gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET",
                "QUERY_STRING":"q=camera&limit=1"},MagicMock())[0])
        self.assertEqual(gather.call_count,1)
        self.assertTrue(body["has_more"])
        self.assertIsNone(body["next_cursor"])
