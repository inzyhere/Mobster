import sys
import unittest
from pathlib import Path

sys.path.insert(0, "app/src/main/python")
import session_sequence as sequence

NOW = 1_800_000_000.


def tokens(value):
    return str(value or "").casefold().split()


def event(title, key, age, kind="watch_complete", **extra):
    return dict(title=title, url=key, at=int((NOW-age)*1000),
                type=kind, surface="home", **extra)


class SessionSequenceTests(unittest.TestCase):
    def model(self, events, surface="home"):
        return sequence.build({"feedback_events": events}, surface, tokens, now=NOW)

    def test_directional_transition_and_current_anchor(self):
        events = [event("camera", "a", 600), event("editing", "b", 500),
                  event("camera", "c", 100)]
        model = self.model(events)
        self.assertEqual(model[0], ("camera",))
        self.assertGreater(sequence.score({"title": "editing"}, model, tokens), 0)
        self.assertEqual(sequence.score({"title": "football"}, model, tokens), 0)

    def test_session_gap_and_surface_isolation(self):
        events = [event("camera", "a", 4000), event("editing", "b", 100)]
        self.assertEqual(self.model(events)[1], {})
        self.assertEqual(self.model(events, "music")[0], ())
        self.assertEqual(self.model([event("camera", "a", 4000)])[0], ())

    def test_progress_ticks_do_not_create_transitions(self):
        tick = event("camera", "a", 500, "watch_duration", value=30, duration=60)
        following = event("editing", "b", 100)
        self.assertEqual(self.model([tick, following]), self.model([tick]*20+[following]))

    def test_rejected_item_breaks_sequence(self):
        events = [event("camera", "a", 500), event("editing", "b", 400),
                  event("lighting", "c", 100), event("editing", "b", 50, "not_interested")]
        self.assertEqual(self.model(events)[1], {})
        self.assertTrue(self.model(events+[event("editing", "b", 10, "undo_not_interested")])[1])

    def test_missing_timestamp_and_impression_are_not_consumption(self):
        row = event("camera", "a", 100)
        row["at"] = 0
        self.assertEqual(self.model([row, event("editing", "b", 10, "impression")])[0], ())

    def test_portable_source_parity(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual((root / "app/src/main/python/session_sequence.py").read_bytes(),
                         (root / "backend/mobster/recommendation/session_sequence.py").read_bytes())


if __name__ == "__main__":
    unittest.main()
