import json
import threading
import unittest
from feed_provider_lanes import LaneState, LaneBroker

class ProviderLaneTests(unittest.TestCase):
    def test_independent_positions_and_scope(self):
        first = LaneState("{}", "home", "", 3)
        first.advance("YouTube:main", 3)
        second = LaneState(json.dumps(first.export()), "home", "", 4)
        self.assertEqual(second.position("YouTube:main"), 4)
        self.assertEqual(second.position("PeerTube:main"), 3)
        self.assertEqual(second.session, first.session)
        self.assertNotEqual(LaneState(json.dumps(first.export()), "shorts", "", 0).session, first.session)

    def test_duplicate_submission_and_capacity(self):
        broker = LaneBroker(workers=1, capacity=2)
        release = threading.Event()
        try:
            one = broker.submit(("a",), release.wait, 2)
            self.assertIs(one, broker.submit(("a",), release.wait, 2))
            self.assertIsNone(broker.submit(("b",), lambda: 2))
            release.set()
            one.result(timeout=3)
            broker.consume(("a",), one)
            self.assertEqual(broker.submit(("b",), lambda: 2).result(timeout=3), 2)
        finally:
            release.set()
            broker.pool.shutdown(wait=True)
