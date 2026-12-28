"""Synthetic transfer checkpoint regression: no external media or provider requests."""
import importlib.util
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

sys.path.insert(0, "app/src/main/python")


class DownloadCheckpointTest(unittest.TestCase):
    def setUp(self):
        if not importlib.util.find_spec("yt_dlp") or not importlib.util.find_spec("requests"):
            self.skipTest("real bridge dependencies required")
        import ytdlp_bridge
        self.bridge = ytdlp_bridge

    def test_explicit_user_command_takes_priority_over_os_checkpoint(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "control"
            checkpoint = Path(temp) / "system-checkpoint"
            self.assertEqual(self.bridge._download_control_command(path), "")
            checkpoint.write_text("pause")
            self.assertEqual(self.bridge._download_control_command(path), "pause")
            path.write_text("cancel")
            self.assertEqual(self.bridge._download_control_command(path), "cancel")
            path.write_text("pause")
            checkpoint.unlink()
            self.assertEqual(self.bridge._download_control_command(path), "pause")

    def test_range_checkpoint_then_exact_resume(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            control = directory / "control"
            checkpoint = directory / "system-checkpoint"
            progress = directory / "progress.json"
            # Synthetic media byte stream, not fetched protected content.
            payload = bytes(range(256)) * 4096
            checkpoint.write_text("pause")
            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *_):
                    pass
                def do_GET(self):
                    match = re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range", ""))
                    if not match:
                        self.send_error(400)
                        return
                    start, end = int(match[1]), int(match[2])
                    data = payload[start:end+1]
                    self.send_response(206)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Type", "video/mp4")
                    self.send_header("ETag", '"fixture-v1"')
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/fixture.mp4"
                with patch.dict(os.environ, {"NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}):
                    first = json.loads(self.bridge.download(url, "best", str(directory), str(progress), str(control)))
                    self.assertTrue(first["paused"])
                    self.assertFalse(control.exists())
                    self.assertTrue((directory / "range_manifest.json").exists())
                    checkpoint.unlink()
                    second = json.loads(self.bridge.download(url, "best", str(directory), str(progress), str(control)))
                    self.assertFalse(second.get("paused", False))
                    self.assertIn("path", second)
                    self.assertEqual(Path(second["path"]).read_bytes(), payload)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
