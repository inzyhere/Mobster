import unittest

from backend.mobster.video_caption import parse_transcript, timestamp


class CaptionFormatTests(unittest.TestCase):
    def doc(self,lang,text):
        return {"model":{"multilingual":True},"params":{"translate":False},
            "result":{"language":lang},"transcription":[
                {"offsets":{"from":0,"to":1800},"text":text}]}

    def test_original_language_unicode(self):
        for language,text in [("hi","नमस्ते दुनिया"),("ur","سلام دنیا"),("en","Hello world")]:
            detected,vtt=parse_transcript(self.doc(language,text),2000)
            self.assertEqual(detected,language)
            self.assertIn(text,vtt)
            self.assertIn("00:00:00.000 --> 00:00:01.800",vtt)

    def test_markup_and_line_breaks_are_plain_text(self):
        _,vtt=parse_transcript(self.doc("en","<b>hello</b>\n\n--> &"),2000)
        self.assertIn("&lt;b&gt;hello&lt;/b&gt; --&gt; &amp;",vtt)

    def test_reject_translated_and_english_only_model(self):
        for key,value in [("params",{"translate":True}),("model",{"multilingual":False})]:
            doc=self.doc("en","hello")
            doc[key]=value
            with self.assertRaises(ValueError):
                parse_transcript(doc,2000)

    def test_no_cues_and_invalid_timing(self):
        doc=self.doc("hi"," ")
        self.assertEqual(parse_transcript(doc,2000),(None,None))
        doc=self.doc("ur","سلام")
        doc["transcription"][0]["offsets"]["to"]=5000
        with self.assertRaises(ValueError):
            parse_transcript(doc,2000)
        self.assertEqual(timestamp(3661002),"01:01:01.002")


class CaptionGrantTests(unittest.TestCase):
    def test_ready_track_is_version_and_viewer_bound(self):
        from unittest.mock import MagicMock
        from backend.mobster.video_caption import optional_caption
        import uuid
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        asset,viewer=str(uuid.uuid4()),str(uuid.uuid4())
        vtt="WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nسلام\n"
        cur.fetchone.return_value=("ur",vtt)
        self.assertEqual(optional_caption(db,asset,viewer),
            {"language":"ur","format":"vtt","automatic":True,"text":vtt})
        query,args=cur.execute.call_args.args
        self.assertEqual(args,(viewer,asset))
        for gate in ("t.source_sha256=u.verified_sha256","t.source_version=u.object_version",
                     "account_block","viewer.account_status='active'","c.publication_state='published'"):
            self.assertIn(gate,query)

    def test_missing_invalid_or_failed_track_does_not_block_playback(self):
        from unittest.mock import MagicMock
        from backend.mobster.video_caption import optional_caption
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        for row in (None,("invalid","WEBVTT\n\n"),("hi","not vtt"),
                    ("en","WEBVTT\n\n"+"a"*262144)):
            cur.fetchone.return_value=row
            self.assertIsNone(optional_caption(db,"asset","viewer"))
        cur.execute.side_effect=RuntimeError("unavailable")
        self.assertIsNone(optional_caption(db,"asset","viewer"))
