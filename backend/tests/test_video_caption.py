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
        cur.fetchall.side_effect=lambda: [(viewer,)] if "FOR SHARE OF a" in cur.execute.call_args.args[0] else [(asset,)]
        self.assertEqual(optional_caption(db,asset,viewer),
            {"language":"ur","format":"vtt","automatic":True,"text":vtt})
        query,args=cur.execute.call_args.args
        self.assertEqual(args,(viewer,asset))
        for gate in ("t.source_sha256=s.source_sha256","t.source_version=s.source_version",
                     "account_block","viewer.account_status='active'","mobster_caption_source"):
            self.assertIn(gate,query)
        cur.fetchall.side_effect=[[(viewer,)],[]]
        self.assertIsNone(optional_caption(db,asset,viewer))

    def test_missing_invalid_or_failed_track_does_not_block_playback(self):
        from unittest.mock import MagicMock
        from backend.mobster.video_caption import optional_caption
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        import uuid
        asset,viewer=str(uuid.uuid4()),str(uuid.uuid4())
        cur.fetchall.side_effect=lambda: [(viewer,)] if "FOR SHARE OF a" in cur.execute.call_args.args[0] else [(asset,)]
        for row in (None,("invalid","WEBVTT\n\n"),("hi","not vtt"),
                    ("en","WEBVTT\n\n"+"a"*262144)):
            cur.fetchone.return_value=row
            self.assertIsNone(optional_caption(db,asset,viewer))
        cur.execute.side_effect=RuntimeError("unavailable")
        self.assertIsNone(optional_caption(db,"asset","viewer"))


class CaptionWindowTests(unittest.TestCase):
    def test_absolute_timestamps_and_single_header(self):
        from backend.mobster.video_caption import merge_window
        doc={"model":{"multilingual":True},"params":{"translate":False},
             "result":{"language":"hi"},"transcription":[
             {"offsets":{"from":0,"to":1500},"text":"नमस्ते"}]}
        lang,first=parse_transcript(doc,300000)
        partial,weights=merge_window("",{},lang,first,300000)
        doc["result"]["language"]="ur"
        doc["transcription"][0]["text"]="سلام"
        lang,second=parse_transcript(doc,300000,offset_ms=300000)
        full,weights=merge_window(partial,weights,lang,second,300000)
        self.assertEqual(full.count("WEBVTT"),1)
        self.assertIn("00:05:00.000 --> 00:05:01.500",full)
        self.assertIn("سلام",full)
        self.assertEqual(weights,{"hi":300000,"ur":300000})

    def test_silent_window_preserves_checkpoint_content(self):
        from backend.mobster.video_caption import merge_window
        text="WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nHello\n\n"
        self.assertEqual(merge_window(text,{"en":300000},None,None,300000),
                         (text,{"en":300000}))

    def test_track_bound_rejects_instead_of_truncating(self):
        from backend.mobster.video_caption import merge_window, MAX_TRACK_BYTES
        with self.assertRaises(OverflowError):
            merge_window("WEBVTT\n\n"+"x"*MAX_TRACK_BYTES,{},"en",
                         "WEBVTT\n\nhello\n\n",1000)

    def test_invalid_offset_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_transcript({},1000,offset_ms=3600000)


class CaptionSourceTests(unittest.TestCase):
    def test_traffic_reservation_is_bounded_and_atomic(self):
        from unittest.mock import Mock
        from backend.mobster.video_caption import reserve_traffic
        cur=Mock(rowcount=1)
        self.assertFalse(reserve_traffic(cur,101,100))
        cur.execute.assert_not_called()
        self.assertTrue(reserve_traffic(cur,80,100))
        self.assertEqual(cur.execute.call_args.args[1],(80,20))
        cur.rowcount=0
        self.assertFalse(reserve_traffic(cur,80,100))

    def test_creator_source_requires_explicit_processing_approval(self):
        from unittest.mock import patch
        from backend.mobster.video_caption import configured_terabox
        with patch.dict("os.environ",{"MOBSTER_TERABOX_CAPTION_PROCESSING_APPROVED":"false"}):
            self.assertIsNone(configured_terabox(None))

    def test_creator_read_checks_full_digest_and_current_identity(self):
        from unittest.mock import MagicMock,patch
        from backend.mobster.video_caption import download_terabox
        from pathlib import Path
        import tempfile,hashlib
        cloud=MagicMock(limit=100,namespace="ns")
        cloud.remaining.return_value=100
        cloud.approved.return_value=True
        target=MagicMock(provider="terabox",size_bytes=3,bucket="terabox",connection_id="cid")
        current=(target,"subject","completed",None,"ns")
        with tempfile.TemporaryDirectory() as folder, \
            patch("backend.mobster.creator_multipart_store.load_multipart_target",return_value=current), \
            patch("backend.mobster.terabox_transfer.Transfer") as factory:
            transfer=factory.return_value
            transfer.read.side_effect=lambda *args: (chunk for chunk in [b"abc"])
            dest=Path(folder)/"source"
            download_terabox(cloud,"owner","upload","42",3,hashlib.sha256(b"abc").hexdigest(),dest)
            self.assertEqual(dest.read_bytes(),b"abc")
            transfer.read.assert_called_once_with(target,"42",0,2)
            transfer.link.assert_called_once_with(target,"42")
            with self.assertRaises(ValueError):
                download_terabox(cloud,"owner","upload","42",3,"0"*64,dest)
            cloud.approved.return_value=False
            with self.assertRaises(ValueError):
                download_terabox(cloud,"owner","upload","42",3,"0"*64,dest)


class CaptionBatchTests(unittest.TestCase):
    def setup_batch(self, duration=900000):
        from unittest.mock import MagicMock
        import uuid
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.rowcount=1
        cid,owner=str(uuid.uuid4()),str(uuid.uuid4())
        digest="a"*64
        source=(cid,"private-source",digest,"v1",100,"neon_object_storage",owner,None)
        cur.fetchone.side_effect=[(True,),None,source,(1,0,None,"",{}),
                                 (1,),(1,),(1,)]
        storage=MagicMock(PROVIDER="neon_object_storage")
        storage.get_object_version.return_value="v1"
        track="WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nHello\n\n"
        windows=[("window","en",track,n,duration) for n in (300000,600000,900000)]
        return db,cur,storage,windows

    def test_three_windows_share_one_transfer_and_commit_each_checkpoint(self):
        from unittest.mock import patch
        from backend.mobster.video_caption import process_one
        db,cur,storage,windows=self.setup_batch()
        with patch("backend.mobster.video_caption.download_bounded") as download, \
             patch("backend.mobster.video_caption.transcribe_window",side_effect=windows) as transcribe:
            self.assertTrue(process_one(db,storage,("whisper","model")))
        download.assert_called_once()
        self.assertEqual([call.args[3] for call in transcribe.call_args_list],[0,300000,600000])
        updates=[call.args[1] for call in cur.execute.call_args_list
                 if "processed_ms=%s,audio_duration_ms=%s" in call.args[0]]
        self.assertEqual([params[0] for params in updates],["processing","processing","ready"])
        self.assertEqual([params[3] for params in updates],[300000,600000,900000])
        self.assertEqual(db.commit.call_count,4)

    def test_shutdown_stops_after_committed_window(self):
        from unittest.mock import patch, Mock
        from backend.mobster.video_caption import process_one
        db,cur,storage,windows=self.setup_batch()
        with patch("backend.mobster.video_caption.download_bounded") as download, \
             patch("backend.mobster.video_caption.transcribe_window",side_effect=windows) as transcribe:
            self.assertTrue(process_one(db,storage,("whisper","model"),
                                       should_stop=Mock(side_effect=[False,True])))
        download.assert_called_once()
        transcribe.assert_called_once()
        updates=[call.args[1] for call in cur.execute.call_args_list
                 if "processed_ms=%s,audio_duration_ms=%s" in call.args[0]]
        self.assertEqual(updates[0][0],"pending")
        self.assertEqual(updates[0][3],300000)

    def test_lost_lease_stops_reuse(self):
        from unittest.mock import patch
        from backend.mobster.video_caption import process_one
        db,cur,storage,windows=self.setup_batch()
        def execute(query,*args):
            cur.rowcount=0 if "processed_ms=%s,audio_duration_ms=%s" in query else 1
        cur.execute.side_effect=execute
        with patch("backend.mobster.video_caption.download_bounded"), \
             patch("backend.mobster.video_caption.transcribe_window",side_effect=windows) as transcribe:
            self.assertTrue(process_one(db,storage,("whisper","model")))
        transcribe.assert_called_once()
