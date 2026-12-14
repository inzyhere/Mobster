import json
import unittest
from unittest.mock import MagicMock,patch
from backend.mobster.video_search import row,rank
from backend.mobster.video_search_personalization import rerank
from backend.mobster.search_gateway import SearchGateway
from backend.mobster.video_search_cursor import VideoSearchCursor

OWNER="11111111-1111-4111-8111-111111111111"


class SearchPersonalizationTests(unittest.TestCase):
    def test_model_never_overrides_query_relevance_or_drops_results(self):
        rows=[dict(video_id="a",title="exact",relevance_tier=100),
              dict(video_id="b",title="related",relevance_tier=60),
              dict(video_id="c",title="exact two",relevance_tier=100)]
        with patch("backend.mobster.video_search_personalization.engine.rank_candidates",
                   return_value=[{"url":"indexed-video:b"},{"url":"indexed-video:c"}]):
            result=rerank(rows,"exact",{}, {})
        self.assertEqual([r["video_id"] for r in result],["c","a","b"])

    def test_cursor_is_bound_to_account_and_mode(self):
        codec=VideoSearchCursor(b"x"*32)
        a=codec.scope("camera",10,["index"],owner=OWNER)
        self.assertNotEqual(a,codec.scope("camera",10,["index"]))
        self.assertNotEqual(a,codec.scope("camera",10,["index"],owner="other"))

    def test_anonymous_opt_in_rejected_before_retrieval(self):
        gateway=SearchGateway(MagicMock(),enabled=True,cursor_secret=b"x"*32,
            authenticate_bearer=MagicMock(),profile_loader=MagicMock())
        start=MagicMock()
        with patch("backend.mobster.search_gateway.gather") as gather:
            gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET",
                     "QUERY_STRING":"q=camera&personalized=1"},start)
        self.assertEqual(start.call_args.args[0],"401 Unauthorized")
        gather.assert_not_called()

    def test_verified_owner_only_and_base_fallback(self):
        loader=MagicMock(side_effect=RuntimeError("profile unavailable"))
        gateway=SearchGateway(MagicMock(),enabled=True,cursor_secret=b"x"*32,
            authenticate_bearer=lambda _:OWNER,profile_loader=loader)
        candidate=row("camera","https://example.org/watch/1",provider="Index")
        with patch("backend.mobster.search_gateway.gather",return_value=({"rust":([candidate],False)},[])):
            result=json.loads(gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET",
              "QUERY_STRING":"q=camera&personalized=1","HTTP_AUTHORIZATION":"Bearer token"},MagicMock())[0])
        loader.assert_called_once_with(OWNER)
        self.assertFalse(result["personalized"])
        self.assertEqual(len(result["results"]),1)
