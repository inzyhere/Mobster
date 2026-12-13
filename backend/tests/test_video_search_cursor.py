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
        gateway=SearchGateway(MagicMock(),enabled=True,cursor_secret=b"x"*32)
        start=MagicMock()
        with patch("backend.mobster.search_gateway.gather",return_value=({"rust":([],True),"archive":([],False)},["peertube"])):
            result=json.loads(gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET","QUERY_STRING":"q=suits&kind=video&limit=20"},start)[0])
        self.assertTrue(result["has_more"])
        token=result["next_cursor"]
        codec=gateway.cursor_codec
        names=["rust","peertube","archive"]
        self.assertEqual(codec.resolve(token,codec.scope("suits",20,names),1,names),
            {"rust":[1,0,False],"peertube":[0,1,False],"archive":[1,0,True]})
        query=urlencode({"q":"different","kind":"video","limit":20,"page":1,"cursor":token})
        gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET","QUERY_STRING":query},start)
        self.assertEqual(start.call_args.args[0],"400 Bad Request")
