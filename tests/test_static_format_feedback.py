import sys
import unittest
sys.path.insert(0, "app/src/main/python")
import recommendation_engine as local
from backend.mobster.recommendation import engine as server

class StaticFormatFeedbackTests(unittest.TestCase):
    def examples(self, engine, media, seconds, extra=()):
        event={"type":media+"_view_duration","media_type":media,"url":"post",
               "title":"filmmaking","surface":"home","value":seconds,"at":1700000000000}
        return engine._event_examples({"feedback_events":[event,*extra]},"home",now_ms=1700000000000)
    def test_static_dwell_has_matching_local_and_server_labels(self):
        for media in ("image","text"):
            self.assertEqual(self.examples(local,media,20),self.examples(server,media,20))
            self.assertEqual(self.examples(local,media,20)[0][1],1)
    def test_brief_exposure_neutral(self):
        for engine in (local,server):
            self.assertEqual(self.examples(engine,"image",2),[])
            self.assertEqual(self.examples(engine,"text",5),[])
    def test_explicit_rejection_overrides_dwell(self):
        reject={"type":"not_interested","url":"post","title":"filmmaking",
                "surface":"home","at":1700000000000}
        for engine in (local,server):
            self.assertEqual(self.examples(engine,"image",20,[reject])[0][1],-1)
