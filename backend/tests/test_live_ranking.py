import unittest
from unittest.mock import patch
from backend.mobster.recommendation import service

class LiveRankingTests(unittest.TestCase):
    def test_verified_video_interests_only_and_no_silent_page_loss(self):
        candidates = [{"contentId":"a","creatorId":"one","title":"Cooking","mediaType":"video"},
                      {"contentId":"b","creatorId":"two","title":"Football","mediaType":"video"}]
        trusted = {"a":candidates[0],"b":candidates[1],"audio":{"mediaType":"audio"}}
        events = [{"contentId":"a","surface":"home","eventType":"like"},
                  {"contentId":"audio","surface":"music","eventType":"like"},
                  {"contentId":"unknown","surface":"shorts","eventType":"like"}]
        with patch.object(service,"rank_feed_candidates",return_value=[candidates[1]]) as rank:
            result=service.rank_live_candidates(candidates,{"events":events},interaction_catalogue=trusted)
        self.assertEqual(result,[candidates[1],candidates[0]])
        args,kwargs=rank.call_args
        self.assertEqual(args[1]["events"],[dict(events[0],surface="live")])
        self.assertEqual(events[0]["surface"],"home")
        self.assertEqual(kwargs["surface"],"live")
        self.assertTrue(kwargs["eligibility_filtered"])

    def test_followed_creator_rank_with_real_engine(self):
        rows=[{"contentId":"a","creatorId":"one","title":"Cooking","mediaType":"video"},
              {"contentId":"b","creatorId":"two","title":"Football","mediaType":"video"}]
        ranked=service.rank_live_candidates(rows,{"followed_creator_ids":["two"]})
        self.assertEqual(ranked[0]["contentId"],"b")
        self.assertEqual({x["contentId"] for x in ranked},{"a","b"})
