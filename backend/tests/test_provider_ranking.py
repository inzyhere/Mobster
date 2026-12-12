import unittest
from unittest.mock import patch
from datetime import datetime, timezone

from backend.mobster.provider_batch import rank_batch
from backend.mobster.recommendation.service import rank_provider_candidates

def row(provider, suffix, title, media="video", **extra):
    return dict(id=provider+":"+suffix,provider=provider,title=title,
        creator="Creator",sourcePage="https://example.org/"+suffix,
        mediaType=media,playbackPolicy="source_page_only",licenseVerified=False,
        liveState="none",**extra)

class ProviderRankingTests(unittest.TestCase):
    def test_reuses_shared_ranker_and_preserves_complete_page(self):
        items=[row("peertube","1","Jazz"),row("peertube","2","Football")]
        with patch("backend.mobster.recommendation.service.engine.rank_candidates") as rank:
            rank.side_effect=lambda candidates,*args,**kwargs: candidates[1:]
            ordered=rank_provider_candidates(items,query="Football")
            self.assertEqual(ordered,[items[1],items[0]])
            candidates,profile=rank.call_args.args
            self.assertEqual(candidates[0]["url"],"external-provider:peertube:1")
            self.assertNotIn("sourcePage",candidates[0])
            self.assertEqual(profile["active_query"],"Football")

    def test_verified_history_changes_ranking(self):
        items=[row("peertube","1","Football highlights"),row("peertube","2","Jazz guitar performance")]
        catalogue={"native-1":{"contentId":"native-1","creatorId":"native-creator",
            "title":"Jazz guitar performance","mediaType":"video"}}
        profile={"events":[{"eventId":"event-1","contentId":"native-1","eventType":"like",
            "occurredAt":datetime.now(timezone.utc).isoformat(),"surface":"home"}]}
        ranked=rank_provider_candidates(items,profile,interaction_catalogue=catalogue)
        self.assertEqual(ranked[0]["id"],"peertube:2")

    def test_music_and_live_gates(self):
        with self.assertRaises(ValueError):
            rank_provider_candidates([row("peertube","1","video")],surface="music")
        with self.assertRaises(ValueError):
            rank_provider_candidates([row("peertube","1","video")],surface="live")

    def test_batch_retains_every_lane_boundary(self):
        video=row("peertube","1","Jazz performance")
        audio=row("openverse","2","Jazz song","audio")
        failure={"key":"peertube:live","surface":"live","q":"jazz","status":"deadline",
            "items":[],"hasMore":True,"continuation":{"cursor":"old"}}
        home={"key":"peertube:home","surface":"home","q":"jazz","status":"ok",
            "items":[video],"hasMore":True,"continuation":{"cursor":"next"}}
        music={"key":"openverse:music","surface":"music","q":"jazz","status":"ok",
            "items":[audio],"hasMore":False,"continuation":None}
        result={"lanes":[home,music,failure],"items":[dict(video,laneKey=home["key"]),
            dict(audio,laneKey=music["key"])],"partial":True,"hasMore":True}
        ranked=rank_batch(result)
        self.assertEqual(ranked["lanes"],result["lanes"])
        self.assertEqual({r["id"] for r in ranked["items"]},{video["id"],audio["id"]})
        self.assertEqual(ranked["ranking"],"shared_engine_v1")
        self.assertTrue(ranked["partial"])
