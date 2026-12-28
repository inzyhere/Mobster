import hashlib
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock

from backend.mobster.video_thumbnail import download_bounded, poster_key, resolve_poster


class VideoPosterTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "requires local FFmpeg")
    def test_real_poster_from_generated_silent_video(self):
        from io import BytesIO
        from PIL import Image
        from backend.mobster.video_thumbnail import extract_poster, MAX_POSTER_BYTES
        with tempfile.TemporaryDirectory() as tmp:
            source, dest = Path(tmp)/"fixture.mp4", Path(tmp)/"poster.jpg"
            # Procedural color bars only: no external media or audio.
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi",
                            "-i", "testsrc2=size=320x180:rate=12", "-t", "2", "-an",
                            "-c:v", "mpeg4", "-threads", "1", str(source)],
                           check=True, timeout=20)
            poster = extract_poster(source, dest)
            self.assertLessEqual(len(poster), MAX_POSTER_BYTES)
            with Image.open(BytesIO(poster)) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertLessEqual(max(image.size), 640)
                self.assertGreater(len(image.getcolors(50000) or []), 1)

    def test_key_is_derived_from_verified_identity(self):
        cid = str(uuid.uuid4())
        self.assertEqual(poster_key(cid,"a"*64),
                         "private/mobster/video-posters/"+cid+"/"+"a"*64)
        with self.assertRaises(ValueError):
            poster_key(cid,"../foreign")

    def test_download_requires_exact_bytes_and_hash(self):
        storage = Mock()
        body = Mock()
        body.iter_chunks.return_value = [b"abc",b"def"]
        storage.client.get_object.return_value = {"Body":body,"ContentLength":6}
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)/"source"
            download_bounded(storage,"key",dest,6,hashlib.sha256(b"abcdef").hexdigest())
            self.assertEqual(dest.read_bytes(),b"abcdef")
            with self.assertRaises(ValueError):
                download_bounded(storage,"key",dest,6,"a"*64)
            body.iter_chunks.return_value = [b"1234567"]
            with self.assertRaises(ValueError):
                download_bounded(storage,"key",dest,6,"a"*64)
        body.close.assert_called()

    def test_changed_poster_not_granted(self):
        from unittest.mock import MagicMock
        db, storage = MagicMock(), Mock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value = ("a"*64,"recorded")
        storage.get_object_version.return_value = "changed"
        self.assertIsNone(resolve_poster(db,storage,str(uuid.uuid4()),"b"*64,300))
        storage.create_media_url.assert_not_called()


    def test_optional_grant_uses_original_asset_and_viewer(self):
        from unittest.mock import MagicMock
        from backend.mobster.video_thumbnail import optional_thumbnail_url
        db, delivery = MagicMock(), Mock()
        asset, viewer = str(uuid.uuid4()), str(uuid.uuid4())
        item = {"sourceType":"catalogue_asset","contentId":asset,"mediaType":"video"}
        delivery.resolve_published_asset.return_value = "https://storage.example/poster"
        self.assertEqual(optional_thumbnail_url(db,delivery,asset,item,viewer),
                         "https://storage.example/poster")
        delivery.resolve_published_asset.assert_called_once_with(db,asset,
            purpose="thumbnail",expires_in_seconds=300,feed_item=item,account_id=viewer)
        for invalid in ("http://storage.example/poster","https://user:pass@storage.example/poster",
                        "https://storage.example:8080/poster",None):
            delivery.resolve_published_asset.return_value = invalid
            self.assertIsNone(optional_thumbnail_url(db,delivery,asset,item,viewer))
        delivery.resolve_published_asset.side_effect = RuntimeError("provider unavailable")
        self.assertIsNone(optional_thumbnail_url(db,delivery,asset,item,viewer))


class PosterLifecycleTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import MagicMock
        self.db = MagicMock()
        self.cur = self.db.cursor.return_value.__enter__.return_value
        self.storage = Mock(PROVIDER="neon_object_storage")
        self.cid, self.owner = str(uuid.uuid4()), str(uuid.uuid4())
        self.digest = "a"*64

    def test_targeted_large_poster_rejects_other_accounts_at_query_gate(self):
        from backend.mobster.video_thumbnail import process_one
        self.cur.fetchone.side_effect = [(True,), None]
        self.assertFalse(process_one(self.db, self.storage, source_limit=96*1024**2,
            preferred_asset=self.cid, preferred_owner=self.owner))
        sql, params = self.cur.execute.call_args.args
        self.assertIn("c.content_id=%s AND c.creator_account_id=%s", sql)
        self.assertEqual(params, (96*1024**2, self.cid, self.owner))
        self.storage.client.get_object.assert_not_called()

    def test_first_stale_observation_only_marks(self):
        from backend.mobster.video_thumbnail import cleanup_one
        self.cur.fetchone.side_effect = [(True,),
            (self.cid,self.digest,self.owner,"ready",262144,None),None,None]
        self.assertEqual(cleanup_one(self.db,self.storage),"marked")
        self.storage.delete_object.assert_not_called()

    def test_expired_detached_poster_deleted_by_exact_key(self):
        from backend.mobster.video_thumbnail import cleanup_one
        self.cur.fetchone.side_effect = [(True,),
            (self.cid,self.digest,self.owner,"ready",262144,object()),None,None]
        self.assertEqual(cleanup_one(self.db,self.storage),"cleaned")
        self.storage.delete_object.assert_called_once_with(poster_key(self.cid,self.digest))
        self.assertIn("DELETE FROM mobster_video_thumbnail",self.cur.execute.call_args.args[0])

    def test_failed_job_retains_tombstone(self):
        from backend.mobster.video_thumbnail import cleanup_one
        self.cur.fetchone.side_effect = [(True,),
            (self.cid,self.digest,self.owner,"failed",262144,object()),(1,),(1,)]
        self.assertEqual(cleanup_one(self.db,self.storage),"cleaned")
        self.assertIn("reserved_bytes=0",self.cur.execute.call_args.args[0])
        self.assertFalse(any("DELETE FROM mobster_video_thumbnail" in call.args[0]
                             for call in self.cur.execute.call_args_list))

    def test_republished_video_keeps_derivative(self):
        from backend.mobster.video_thumbnail import cleanup_one
        self.cur.fetchone.side_effect = [(True,),
            (self.cid,self.digest,self.owner,"ready",262144,object()),(1,),(1,)]
        self.assertEqual(cleanup_one(self.db,self.storage),"retained")
        self.storage.delete_object.assert_not_called()

    def test_remote_failure_does_not_release_reservation(self):
        from backend.mobster.video_thumbnail import cleanup_one
        self.cur.fetchone.side_effect = [(True,),
            (self.cid,self.digest,self.owner,"ready",262144,object()),None,None]
        self.storage.delete_object.side_effect = OSError("provider unavailable")
        with self.assertRaises(OSError):
            cleanup_one(self.db,self.storage)
        self.assertFalse(any("DELETE FROM mobster_video_thumbnail" in call.args[0]
                             or "reserved_bytes=0" in call.args[0]
                             for call in self.cur.execute.call_args_list))
