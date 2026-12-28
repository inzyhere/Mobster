"""Offline integration: original video bytes survive the direct native download route."""
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, "app/src/main/python")


class PublicDirectVideoTransferTests(unittest.TestCase):
    def test_generated_video_download_is_identical_and_decodable(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("requires local FFmpeg")
        # This test is intentionally isolated from provider pages and external
        # network. Run where the real Python bridge dependencies are available.
        for dependency in ("yt_dlp", "requests"):
            try:
                if importlib.util.find_spec(dependency) is None:
                    self.skipTest("requires installed " + dependency)
            except ValueError:
                self.skipTest("requires real installed " + dependency)
        import feed_bridge
        import ytdlp_bridge
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "silent.mp4"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=320x180:rate=12", "-t", "2", "-an", "-c:v",
                            "mpeg4", "-threads", "1", str(source)], check=True, timeout=20)
            body = source.read_bytes()

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *_):
                    pass

                def do_GET(self):
                    if self.path != "/silent.mp4":
                        self.send_error(404)
                        return
                    match = re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range",""))
                    start, end = (int(match[1]), int(match[2])) if match else (0,len(body)-1)
                    if not 0 <= start <= end < len(body):
                        self.send_error(416)
                        return
                    self.send_response(206 if match else 200)
                    self.send_header("Content-Type", "video/mp4")
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("ETag", '"synthetic-v1"')
                    if match:
                        self.send_header("Content-Range", f"bytes {start}-{end}/{len(body)}")
                    self.send_header("Content-Length", str(end-start+1))
                    self.end_headers()
                    self.wfile.write(body[start:end+1])

            server = ThreadingHTTPServer(("127.0.0.1",0),Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/silent.mp4"
                route = feed_bridge._direct_media_playback(url,{})
                self.assertTrue(route["ok"])
                self.assertEqual(route["mime_type"], "video/mp4")
                with patch.dict("os.environ", {"NO_PROXY":"127.0.0.1,localhost",
                                               "no_proxy":"127.0.0.1,localhost"}):
                    fmt = ytdlp_bridge._probe_direct_media(url)
                    self.assertEqual(fmt["formats"][0]["filesize"], len(body))
                    with patch.object(ytdlp_bridge, "YoutubeDL",
                                      side_effect=AssertionError("unexpected extractor fallback")):
                        result = json.loads(ytdlp_bridge.download(url, "best", str(root/"out"),
                            str(root/"progress.json"), str(root/"control.json")))
                output = Path(result["path"])
                self.assertEqual(hashlib.sha256(output.read_bytes()).digest(),
                                 hashlib.sha256(body).digest())
                subprocess.run(["ffmpeg","-nostdin","-v","error","-i",str(output),"-f","null","-"],
                               check=True, timeout=20)
            finally:
                server.shutdown()
                server.server_close()
                thread.join()


if __name__ == "__main__":
    unittest.main()
