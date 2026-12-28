"""Offline license/identity/transport regressions; no third-party media is fetched."""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, "app/src/main/python")
import public_domain_video as pd
import feed_bridge
import ytdlp_bridge

ID = "abcdefghijk"
WATCH = "https://www.youtube.com/watch?v=" + ID
TITLE = "File:Silent public domain test.webm"
PAGE = "https://commons.wikimedia.org/wiki/File:Silent_public_domain_test.webm"
FILENAME = "Silent_public_domain_test.webm"
ORIGINAL = "https://upload.wikimedia.org/wikipedia/commons/a/ab/" + FILENAME
MP4 = "https://upload.wikimedia.org/wikipedia/commons/transcoded/a/ab/" + FILENAME + "/" + FILENAME + ".720p.mp4"


def payload():
    return {"query": {"pages": [{"ns": 6, "title": TITLE, "videoinfo": [{
        "url": ORIGINAL + "?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original",
        "mime": "video/webm", "mediatype": "VIDEO", "size": 11111, "duration": 10.0,
        "extmetadata": {"LicenseShortName": {"value": "Public domain"},
                         "License": {"value": "pd"}, "UsageTerms": {"value": "Public domain"},
                         "Copyrighted": {"value": "False"}, "Restrictions": {"value": ""},
                         "Credit": {"value": '<a href="' + WATCH + '">Source video</a>'}},
        "derivatives": [{"src": MP4, "type": 'video/mp4; codecs="avc1"', "height": 720}]
    }]}]}}


def info(p):
    return p["query"]["pages"][0]["videoinfo"][0]


class PublicDomainSourceTests(TestCase):
    def test_exact_title_verified_public_domain_and_native_derivative(self):
        r = pd.select_public_domain_video(payload(), TITLE)
        self.assertEqual(r["url"], MP4)
        self.assertEqual(r["license"], "public domain")
        self.assertEqual(r["mime_type"], "video/mp4")
        self.assertEqual(r["audio_url"], "")
        self.assertTrue(r["source_url"].startswith("https://commons.wikimedia.org/wiki/"))

    def test_cc0_with_explicit_license_url_is_eligible(self):
        p = payload()
        md = info(p)["extmetadata"]
        md["LicenseShortName"] = {"value": "CC0"}
        md["LicenseUrl"] = {"value": "https://creativecommons.org/publicdomain/zero/1.0/"}
        self.assertEqual(pd.select_public_domain_video(p, TITLE)["license"], "cc0")

    def test_missing_conflicting_or_copyrighted_rights_fail_closed(self):
        for key, value in [("Copyrighted", "True"), ("License", "cc-by-sa-4.0"),
                           ("UsageTerms", "Copyrighted"), ("LicenseShortName", "CC BY"),
                           ("Restrictions", "Noncommercial"), ("LicenseUrl", "https://other.example/publicdomain/zero/1.0/")]:
            with self.subTest(key=key):
                p = payload(); info(p)["extmetadata"][key] = {"value": value}
                with self.assertRaises(pd.PublicDomainVideoUnavailable): pd.select_public_domain_video(p, TITLE)
        p = payload(); del info(p)["extmetadata"]["Copyrighted"]
        with self.assertRaises(pd.PublicDomainVideoUnavailable): pd.select_public_domain_video(p, TITLE)

    def test_actual_video_and_exact_cdn_file_required(self):
        for key, value in [("mime", "audio/ogg"), ("mediatype", "AUDIO"), ("url", "https://other.example/test.webm"),
                           ("url", ORIGINAL + "?token=private"), ("url", "https://upload.wikimedia.org/wikipedia/commons/a/ab/different.webm")]:
            with self.subTest(key=key, value=value):
                p = payload(); info(p)[key] = value
                with self.assertRaises(pd.PublicDomainVideoUnavailable): pd.select_public_domain_video(p, TITLE)
        p = payload(); p["query"]["pages"][0]["title"] = "File:Another.webm"
        with self.assertRaises(pd.PublicDomainVideoUnavailable): pd.select_public_domain_video(p, TITLE)

    def test_exact_youtube_id_credit_and_license_required(self):
        search = {"query": {"search": [{"title": TITLE}]}}
        with patch.object(pd, "_commons_api", return_value=search), patch.object(pd, "_video_info", return_value=payload()):
            result = pd.resolve_youtube_public_domain_mirror(WATCH)
            self.assertEqual(result["original_source_url"], WATCH)
            self.assertEqual(result["url"], MP4)
        for credit in ["Public domain " + WATCH, '<a href="https://youtube.com.evil.test/watch?v=' + ID + '">Fake</a>',
                       '<a href="https://www.youtube.com/watch?v=12345678901">Wrong</a>']:
            p = payload(); info(p)["extmetadata"]["Credit"] = {"value": credit}
            with patch.object(pd, "_commons_api", return_value=search), patch.object(pd, "_video_info", return_value=p):
                with self.assertRaises(pd.PublicDomainVideoUnavailable): pd.resolve_youtube_public_domain_mirror(WATCH)

    def test_multiple_conflicting_credited_mirrors_do_not_select_by_title(self):
        p = payload()
        second = copy.deepcopy(p["query"]["pages"][0]); second["title"] = "File:Other edit.webm"
        second_info = second["videoinfo"][0]
        second_info["url"] = "https://upload.wikimedia.org/wikipedia/commons/a/aa/Other_edit.webm"
        second_info["derivatives"] = []; second_info["duration"] = 90
        p["query"]["pages"].append(second)
        search = {"query": {"search": [{"title": TITLE}, {"title": second["title"]}]}}
        with patch.object(pd, "_commons_api", return_value=search), patch.object(pd, "_video_info", return_value=p):
            with self.assertRaises(pd.PublicDomainVideoUnavailable): pd.resolve_youtube_public_domain_mirror(WATCH)

    def test_source_without_verified_mirror_never_calls_generic_extractor_or_audio(self):
        denied = pd.PublicDomainVideoUnavailable("No exact public-domain copy")
        with patch.object(feed_bridge, "resolve_public_domain_source", side_effect=denied) as mirror, \
             patch.object(feed_bridge.yt_dlp, "YoutubeDL") as generic:
            self.assertFalse(json.loads(feed_bridge.resolve_playback_url(WATCH))["ok"])
            mirror.assert_called_once()
            self.assertFalse(json.loads(feed_bridge.resolve_playback_url(WATCH, audio_only=True))["ok"])
            mirror.assert_called_once(); generic.assert_not_called()
        with patch.object(ytdlp_bridge, "resolve_public_domain_source", side_effect=denied), \
             patch.object(ytdlp_bridge, "YoutubeDL") as generic, patch.object(ytdlp_bridge, "_locate_extractor", return_value={}):
            self.assertFalse(json.loads(ytdlp_bridge.analyze(WATCH))["ok"])
            generic.assert_not_called()
            with tempfile.TemporaryDirectory() as d:
                with self.assertRaises(pd.PublicDomainVideoUnavailable):
                    ytdlp_bridge.download(WATCH, "best", d, d+"/progress", d+"/control")
            generic.assert_not_called()

    def test_success_analysis_and_playback_reuse_verified_descriptor(self):
        result = pd.select_public_domain_video(payload(), TITLE)
        with patch.object(feed_bridge, "resolve_public_domain_source", return_value=result), \
             patch.object(feed_bridge.yt_dlp, "YoutubeDL") as generic:
            self.assertEqual(json.loads(feed_bridge.resolve_playback_url(PAGE))["url"], MP4)
            generic.assert_not_called()
        with patch.object(ytdlp_bridge, "resolve_public_domain_source", return_value=result), \
             patch.object(ytdlp_bridge, "YoutubeDL") as generic, patch.object(ytdlp_bridge, "_locate_extractor", return_value={}):
            r=json.loads(ytdlp_bridge.analyze(WATCH))
            self.assertTrue(r["ok"]); self.assertEqual(r["source_url"], result["source_url"])
            self.assertEqual(r["formats"][0]["format_id"], "best")
            self.assertEqual(r["formats"][0]["ext"], "mp4")
            generic.assert_not_called()

    def test_youtube_raw_transport_and_ambiguous_id_are_not_valid(self):
        for url in ["https://googlevideo.com/video.mp4", "https://www.youtube.com/watch?v=abcdefghijk&v=12345678901",
                    "https://user@youtube.com/watch?v=abcdefghijk", "http://youtu.be/abcdefghijk", "https://youtu.be/abcdefghijk/extra"]:
            self.assertIsNone(pd.exact_youtube_video_id(url))
        self.assertIsNone(feed_bridge._direct_media_playback(PAGE, {}))
        self.assertIsNone(feed_bridge._direct_media_playback("https://googlevideo.com/video.mp4", {}))

    def test_verified_download_real_bytes_no_page_extractor(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("requires local FFmpeg")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); clip = root / "silent.mp4"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=12",
                            "-t", "1", "-an", "-c:v", "mpeg4", "-threads", "1", str(clip)], check=True)
            body = clip.read_bytes()
            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *_): pass
                def do_GET(self):
                    match = re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range", ""))
                    if self.path != "/silent.mp4" or not match:
                        self.send_error(404); return
                    start, end = map(int, match.groups())
                    if not 0 <= start <= end < len(body): self.send_error(416); return
                    self.send_response(206); self.send_header("Content-Type", "video/mp4")
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(body)}")
                    self.send_header("ETag", '"synthetic-test-v1"'); self.send_header("Content-Length", str(end-start+1))
                    self.end_headers(); self.wfile.write(body[start:end+1])
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
            try:
                descriptor = pd.select_public_domain_video(payload(), TITLE)
                descriptor["url"] = f"http://127.0.0.1:{server.server_port}/silent.mp4"
                with patch.object(ytdlp_bridge, "resolve_public_domain_source", return_value=descriptor) as verify, \
                     patch.object(ytdlp_bridge, "YoutubeDL", side_effect=AssertionError("no page extractor")), \
                     patch.dict(os.environ, {"NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}):
                    result = json.loads(ytdlp_bridge.download(WATCH, "best", str(root/"out"), str(root/"progress"), str(root/"control")))
                verify.assert_called_once_with(WATCH)
                output = Path(result["path"])
                self.assertEqual(hashlib.sha256(output.read_bytes()).digest(), hashlib.sha256(body).digest())
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(output), "-f", "null", "-"], check=True)
            finally:
                server.shutdown(); server.server_close(); thread.join()
