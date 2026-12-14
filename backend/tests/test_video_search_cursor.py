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
