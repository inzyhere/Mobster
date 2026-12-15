import hashlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from backend.mobster.video_hls import build_package, validate_variant


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
class HlsPackageTests(unittest.TestCase):
    def fixture(self, folder, dimensions, duration):
        source=Path(folder)/"source.mp4"
        subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi",
            "-i","testsrc2=size="+dimensions+":rate=24","-f","lavfi",
            "-i","sine=frequency=440:sample_rate=48000","-t",str(duration),
            "-c:v","libx264","-threads","2","-c:a","aac",str(source)],timeout=30,check=True)
        return source

    def test_landscape_aligned_real_segments(self):
        with tempfile.TemporaryDirectory() as folder:
            source=self.fixture(folder,"640x360",9)
            output=Path(folder)/"package"
            info=build_package(source,output,[144,240,480])
            self.assertEqual([v["quality"] for v in info["variants"]],[144,240])
            for variant in info["variants"]:
                self.assertEqual([x["duration"] for x in variant["segments"]],[4,4,1])
                for segment in variant["segments"]:
                    data=(output/str(variant["quality"])/segment["name"]).read_bytes()
                    self.assertEqual(hashlib.sha256(data).hexdigest(),segment["sha256"])
            master=(output/"master.m3u8").read_text()
            self.assertIn("144/index.m3u8",master)
            self.assertIn("240/index.m3u8",master)
            self.assertNotIn("480/index.m3u8",master)
            self.assertEqual(info["totalBytes"],sum(p.stat().st_size for p in output.rglob("*") if p.is_file()))

    def test_short_portrait_clip_preserves_orientation(self):
        with tempfile.TemporaryDirectory() as folder:
            source=self.fixture(folder,"360x640",2)
            output=Path(folder)/"package"
            info=build_package(source,output,[144,240])
            for variant in info["variants"]:
                self.assertLess(variant["width"],variant["height"])
                self.assertEqual(variant["width"],variant["quality"])
                self.assertEqual(len(variant["segments"]),1)

    def test_no_fake_adaptive_package_with_one_quality(self):
        with tempfile.TemporaryDirectory() as folder:
            source=self.fixture(folder,"640x360",2)
            output=Path(folder)/"package"
            self.assertIsNone(build_package(source,output,[144,720]))
            self.assertFalse(output.exists())


class HlsManifestSafetyTests(unittest.TestCase):
    def test_external_or_traversal_uris_rejected(self):
        header=("#EXTM3U\n#EXT-X-VERSION:6\n#EXT-X-TARGETDURATION:4\n"
            "#EXT-X-MEDIA-SEQUENCE:0\n#EXT-X-PLAYLIST-TYPE:VOD\n"
            "#EXT-X-INDEPENDENT-SEGMENTS\n#EXTINF:4.000000,\n")
        for uri in ("../outside.ts","https://example.com/video.ts","seg001.ts"):
            with self.subTest(uri=uri), tempfile.TemporaryDirectory() as folder:
                (Path(folder)/"index.m3u8").write_text(header+uri+"\n#EXT-X-ENDLIST\n")
                with self.assertRaises(ValueError):
                    validate_variant(folder,144,4,[])
