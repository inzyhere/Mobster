import sys
import unittest
from pathlib import Path

sys.path.insert(0, "app/src/main/python")
import temporal_interests as temporal
import recommendation_engine as ranking
import home_topics

NOW = 1_800_000_000.


def event(kind, url="one", title="cricket", age=0, surface="home", **extra):
    return dict(type=kind, url=url, title=title, at=int((NOW-age)*1000),
                surface=surface, **extra)


class TemporalInterestTests(unittest.TestCase):
    def score(self, events, title="cricket", surface="home"):
        signals = temporal.interest_signals({"feedback_events": events},
                                             surface, ranking._tokens, now=NOW)
        return temporal.score({"title": title}, signals, ranking._tokens)

    def test_recent_interest_outweighs_equivalent_old_interest(self):
        self.assertGreater(self.score([event("like")]),
                           self.score([event("like", age=30*86400)]))

    def test_repeated_watch_ticks_do_not_multiply_evidence(self):
        tick = event("watch_duration", value=40, duration=60)
        self.assertEqual(self.score([tick]), self.score([tick]*50))

    def test_short_progress_is_not_qualified_and_watched_swipe_is_neutral(self):
        self.assertEqual(self.score([event("watch_duration",value=1,duration=2)]),0)
        watched=event("watch_duration",value=15,duration=20)
        self.assertGreater(self.score([watched]),0)
        self.assertEqual(self.score([watched]),self.score([watched,event("swipe_away")]))
        self.assertLess(self.score([event("swipe_away")]),0)

    def test_explicit_rejection_overrides_passive_completion_and_is_reversible(self):
        events = [event("watch_complete"), event("not_interested")]
        self.assertLess(self.score(events), 0)
        self.assertGreater(self.score(events + [event("undo_not_interested")]), 0)
        examples = ranking._event_examples({"feedback_events": [
            event("watch_duration", value=60, duration=60),
            event("dislike")]}, "home", int(NOW*1000))
        self.assertEqual(examples[0][1], -1)

    def test_surface_transfer_is_bounded_and_music_is_separate(self):
        events = [event("like", surface="shorts")]
        self.assertGreater(self.score(events, surface="shorts"),
                           self.score(events, surface="home"))
        self.assertEqual(self.score(events, surface="music"), 0)

    def test_missing_or_future_timestamp_does_not_create_recent_interest(self):
        for at in (0, (NOW+86400)*1000):
            row = event("like")
            row["at"] = at
            short, long = temporal.interest_signals({"feedback_events": [row]},
                                                   "home", ranking._tokens, now=NOW)
            self.assertEqual(short["cricket"], 0)
            self.assertGreater(long["cricket"], 0)

    def test_chips_adapt_to_newer_topic(self):
        profile = {"feedback_events": [
            event("like", title="Cricket", age=90*86400),
            event("like", url="two", title="Filmmaking")]}
        labels = home_topics.interest_topics(profile, now=NOW)
        self.assertLess(labels.index("Filmmaking"), labels.index("Cricket"))

    def test_portable_source_parity(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual((root / "app/src/main/python/temporal_interests.py").read_bytes(),
                         (root / "backend/mobster/recommendation/temporal_interests.py").read_bytes())


if __name__ == "__main__":
    unittest.main()
