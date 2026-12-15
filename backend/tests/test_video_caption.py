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
