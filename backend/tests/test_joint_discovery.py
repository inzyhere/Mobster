import unittest
from unittest.mock import patch
from backend.mobster.recommendation.service import joint_discovery_order
from backend.mobster.provider_batch import native_request

class JointDiscoveryTests(unittest.TestCase):
    def test_joint_engine_single_call_and_complete_order(self):
        native={"contentId":"native","creatorId":"creator","title":"Jazz","sourceType":"catalogue_asset","mediaType":"audio"}
        external={"id":"peertube:video","provider":"peertube","title":"Jazz concert","mediaType":"video","laneKey":"peertube:home","playbackPolicy":"source_page_only","licenseVerified":False}
        with patch("backend.mobster.recommendation.service.engine.rank_candidates",side_effect=lambda rows,*a,**k: rows[::-1]) as rank:
            result=joint_discovery_order([native],[external],query="Jazz")
        self.assertEqual(rank.call_count,1)
        self.assertEqual(result,[{"kind":"external","id":"peertube:video","laneKey":"peertube:home"},{"kind":"native","id":"native"}])
    def test_native_request_is_bounded(self):
        self.assertEqual(native_request({"nativeMusic":{"q":" jazz "}}),"jazz")
        with self.assertRaises(ValueError):
            native_request({"nativeMusic":{"q":"jazz","contentIds":["arbitrary"]}})
