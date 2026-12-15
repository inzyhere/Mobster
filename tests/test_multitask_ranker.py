import sys
import unittest
sys.path.insert(0, "app/src/main/python")
from multitask_ranker import build_outcomes, outcome_score

def tokens(text):
    return str(text or "").lower().split()

def event(kind, url="a", title="science", **kwargs):
    return dict(type=kind, url=url, title=title, surface="home", **kwargs)

class MultitaskRankerTests(unittest.TestCase):
    def score(self, events, title="science", surface="home"):
        return outcome_score({"title": title}, build_outcomes({"feedback_events": events}, surface, tokens), tokens)

    def test_unknown_impression_is_neutral(self):
        self.assertEqual(self.score([event("impression")]), 0)

    def test_watch_checkpoints_do_not_multiply_evidence(self):
        tick = event("watch_duration", value=40, duration=50)
        self.assertAlmostEqual(self.score([tick]), self.score([tick]*50))

    def test_negative_satisfaction_outweighs_completion(self):
        self.assertLess(self.score([event("watch_complete"), event("not_satisfied")]), 0)

    def test_undo_and_surface_isolation(self):
        self.assertEqual(self.score([event("like"), event("unlike")]), 0)
        self.assertEqual(self.score([event("like")], surface="shorts"), 0)

    def test_completion_evidence_decays_and_impression_does_not_refresh_it(self):
        now=2_000_000_000
        def score(events):
            return outcome_score({"title":"science"}, build_outcomes({"feedback_events":events},"home",tokens,now=now),tokens)
        recent=event("watch_complete",at=now-10)
        old=event("watch_complete",at=now-90*86400)
        self.assertGreater(score([recent]),score([old]))
        self.assertGreater(score([old]),0)
        self.assertAlmostEqual(score([old]),score([old,event("impression",at=now)]))

    def test_unseen_topics_have_neutral_prior(self):
        self.assertEqual(self.score([event("like")], title="football"), 0)

if __name__ == "__main__":
    unittest.main()
