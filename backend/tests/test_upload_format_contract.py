"""Media selection, direct-provider admission and serving share the same types."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from mobster.neon_object_storage import NeonObjectStorage
from mobster.public_media_policy import MEDIA, EXTENSIONS, AUDIO, VIDEO
from mobster.media_delivery import NeonMediaDeliveryAdapter
from mobster.terabox_transfer import EXTENSIONS as TERA_TYPES

ROOT = Path(__file__).resolve().parents[2]
KOTLIN = ROOT / "app/src/main/java/com/inzyhere/universalvideoextractor"

class UploadFormatContractTests(unittest.TestCase):
    def test_ingestion_delivery_provider_and_android_agree(self):
        kotlin = (KOTLIN / "MobsterUploadFormats.kt").read_text().split("private val byExtension")[0]
        android = dict(re.findall(r'"([^"]+/[^"]+)" to "([^"]+)"', kotlin))
        self.assertEqual(android, EXTENSIONS)
        self.assertEqual(set(TERA_TYPES), MEDIA)
        self.assertTrue(MEDIA <= NeonMediaDeliveryAdapter._SAFE_MIME_TYPES)
        self.assertTrue(AUDIO and VIDEO)
        self.assertTrue(all(x.startswith("audio/") for x in AUDIO))
        self.assertTrue(all(x.startswith("video/") for x in VIDEO))

    def test_picker_is_multi_with_family_filters(self):
        ui = (KOTLIN / "MobsterNativeUploadsScreen.kt").read_text()
        create = (KOTLIN / "MobsterCreateScreen.kt").read_text()
        self.assertIn("ActivityResultContracts.OpenMultipleDocuments()", ui)
        self.assertIn("uris.distinct()", ui)
        self.assertIn("drafts = drafts + accepted", ui)
        self.assertIn("val batch = drafts.map", ui)
        self.assertIn("MobsterBackgroundUploads.nativeItem", ui)
        self.assertIn("MobsterBackgroundUploads.enqueue(context,owner,batch)", ui)
        self.assertNotIn("MobsterNativeUpload.upload(", ui)
        self.assertNotIn("BackHandler(enabled = uploading)", ui)
        queue = (KOTLIN / "MobsterBackgroundUploads.kt").read_text()
        self.assertIn("takePersistableUriPermission", queue)
        self.assertIn("editor.commit()", queue)
        self.assertIn("enqueueUniqueWork", queue)
        self.assertIn("MobsterBackgroundPost.process", queue)
        self.assertIn('listOf("video/*", "audio/*")', create)
        self.assertIn("MobsterUploadFormats.accepts", ui)

    def test_binary_format_signatures(self):
        ogg = b"OggS" + b"\0"*22 + b"\x01\x08" + b"OpusHead"
        ts = b"\x47" + b"\0"*187 + b"\x47" + b"\0"*187 + b"\x47"
        for payload, mime in (
            (b"RIFF1234WAVErest", "audio/wav"),
            (b"RIFF1234AVI rest", "video/x-msvideo"),
            (b"#!AMR\nrest", "audio/amr"),
            (b"#!AMR-WB\nrest", "audio/amr-wb"),
            (b"\xff\xf1\x50\x80\x00\x1f\xfc", "audio/aac"),
            (ogg, "audio/ogg"),
            (b"\x1aE\xdf\xa3matroska", "video/x-matroska"),
            (b"0000ftypqt  rest", "video/quicktime"),
            (b"0000ftyp3gp6rest", "video/3gpp"),
            (b"0000ftyp3g2arest", "video/3gpp2"),
            (ts, "video/mp2t"),
            (b"\x00\x00\x01\xba", "video/mpeg"),
            (b"FLV\x01\x05\x00\x00\x00\x09", "video/x-flv"),
        ):
            with self.subTest(mime=mime):
                self.assertEqual(NeonObjectStorage._detect_mime(payload), mime)
                self.assertIn(mime, MEDIA)
        for payload in (b"PK\x03\x04rest", b"%PDF-rest", b"<html>not media</html>", b"OggSunknown"):
            self.assertNotIn(NeonObjectStorage._detect_mime(payload), MEDIA)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg unavailable")
    def test_generated_files_match_admission(self):
        # Silent audio / solid-color video, not a third-party media file.
        cases = [
            ("mp3", "audio/mpeg", ["-c:a", "libmp3lame"]),
            ("flac", "audio/flac", ["-c:a", "flac"]),
            ("wav", "audio/wav", ["-c:a", "pcm_s16le"]),
            ("m4a", "audio/mp4", ["-c:a", "aac"]),
            ("aac", "audio/aac", ["-c:a", "aac"]),
            ("ogg", "audio/ogg", ["-c:a", "libvorbis"]),
            ("opus", "audio/ogg", ["-c:a", "libopus"]),
            ("mp4", "video/mp4", ["-c:v", "libx264"]),
            ("mkv", "video/x-matroska", ["-c:v", "libx264"]),
            ("webm", "video/webm", ["-c:v", "libvpx-vp9"]),
            ("mov", "video/quicktime", ["-c:v", "libx264"]),
            ("avi", "video/x-msvideo", ["-c:v", "mpeg4"]),
            ("ts", "video/mp2t", ["-c:v", "libx264"]),
            ("mpg", "video/mpeg", ["-c:v", "mpeg2video"]),
            ("flv", "video/x-flv", ["-c:v", "libx264"]),
            ("3gp", "video/3gpp", ["-c:v", "libx264"]),
            ("3g2", "video/3gpp2", ["-c:v", "libx264"]),
        ]
        encoders = subprocess.run(["ffmpeg","-hide_banner","-encoders"], capture_output=True, text=True, check=True).stdout
        with tempfile.TemporaryDirectory() as temp:
            for ext, mime, codec in cases:
                with self.subTest(ext=ext):
                    if not re.search(r"\b" + re.escape(codec[-1]) + r"\b", encoders):
                        self.skipTest("fixture encoder unavailable: " + codec[-1])
                    path = Path(temp) / ("sample." + ext)
                    source = "anullsrc=r=48000:cl=mono" if mime.startswith("audio/") else "color=c=black:s=64x64:r=25"
                    subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",source,
                        "-t","0.5","-threads","1",*codec,str(path)], check=True, capture_output=True, timeout=30)
                    with path.open("rb") as stream:
                        self.assertEqual(NeonObjectStorage._detect_mime(stream.read(8192)), mime)
