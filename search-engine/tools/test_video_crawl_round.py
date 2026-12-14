import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from video_crawl_round import crawl_round


class CrawlRoundTests(unittest.TestCase):
    def test_existing_frontier_and_dry_run_only(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "node"
            binary.touch()
            binary.chmod(0o700)
            seeds = root / "seeds"
            seeds.write_text("https://example.org/watch/1")
            data = root / "data"
            output = root / "export"
            calls = []
            def run(args, **kwargs):
                calls.append((args, kwargs))
                if args[1] == "export-video-snapshot-dir":
                    output.mkdir()
                    (output / "manifest.json").write_text(json.dumps({"records": 2, "shards": 1}))
            with patch.dict(os.environ, {"DATABASE_URL": "private"}):
                result = crawl_round(binary, data, seeds, output, 50, max_seconds=120, seed_only=True, run=run)
            self.assertEqual([args[1] for args, _ in calls[:4]],
                             ["init", "seed-file", "crawl-run", "export-video-snapshot-dir"])
            self.assertEqual(calls[2][0][2], "-")
            self.assertEqual(calls[2][0][-2:], ["120", "seed-only"])
            self.assertEqual(result["soft_crawl_seconds"],120)
            self.assertTrue(all("DATABASE_URL" not in opts["env"] for _, opts in calls))
            self.assertNotIn("--apply", calls[-1][0])
            self.assertEqual(result["exported_records"], 2)
            self.assertFalse(result["database_applied"])

    def test_refuses_existing_or_nested_snapshot_before_running(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "data"
            existing = root / "existing"
            existing.mkdir()
            for target in (existing, data, data / "export"):
                with self.assertRaises(ValueError):
                    crawl_round(root / "node", data, root / "seeds", target, 50)

    def test_rejects_unbounded_round(self):
        with self.assertRaises(ValueError):
            crawl_round("node", "data", "seeds", "export", 1001)
