import hashlib
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock

from backend.mobster.video_rendition import (
    QUALITIES, MAX_OUTPUT, output_limit, rendition_key, encode, cleanup_one,
)


class RenditionIdentityTests(unittest.TestCase):
    def test_version_and_resolution_isolate_objects(self):
        cid=str(uuid.uuid4())
        digest="a"*64
        key=rendition_key(cid,digest,"version1",240)
        self.assertNotEqual(key,rendition_key(cid,digest,"version2",240))
        self.assertNotEqual(key,rendition_key(cid,digest,"version1",360))
        self.assertTrue(key.startswith("private/mobster/video-renditions/"+cid+"/"))
        with self.assertRaises(ValueError):
            rendition_key(cid,"../unsafe","version1",240)

    def test_budget_bound(self):
        self.assertTrue(all(0<output_limit(q)<=MAX_OUTPUT for q in QUALITIES))
        self.assertLess(output_limit(144),output_limit(1080))

    def test_cleanup_grace_and_exact_key(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        storage=MagicMock(PROVIDER="neon_object_storage")
        cid,owner=str(uuid.uuid4()),str(uuid.uuid4())
        digest="b"*64
        row=(cid,digest,"version",240,owner,"ready",123,None)
        cur.fetchone.side_effect=[(True,),row,None]
        self.assertEqual(cleanup_one(db,storage),"marked")
        storage.delete_object.assert_not_called()
        cur.fetchone.side_effect=[(True,),row[:-1]+(object(),),None]
        self.assertEqual(cleanup_one(db,storage),"cleaned")
        storage.delete_object.assert_called_once_with(rendition_key(cid,digest,"version",240))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
class RenditionEncoderTests(unittest.TestCase):
    def test_real_portrait_and_landscape_without_upscaling(self):
        for geometry in ("640x360","360x640"):
            with self.subTest(geometry=geometry), tempfile.TemporaryDirectory() as folder:
                src=Path(folder)/"source.mp4"
                dest=Path(folder)/"result.mp4"
                subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi",
                    "-i","testsrc2=size="+geometry+":rate=24","-f","lavfi",
                    "-i","sine=frequency=440:sample_rate=48000","-t","2",
                    "-c:v","libx264","-threads","2","-c:a","aac",str(src)],check=True,timeout=30)
                self.assertIsNone(encode(src,dest,480))
                w,h,n,sha=encode(src,dest,240)
                self.assertEqual(min(w,h),240)
                self.assertEqual(w>h,geometry=="640x360")
                self.assertEqual(n,dest.stat().st_size)
                self.assertEqual(sha,hashlib.sha256(dest.read_bytes()).hexdigest())
