import tempfile
import unittest
from pathlib import Path

from tools.build_rootencoder_candidate import verify_test_reports


class RootEncoderReportTests(unittest.TestCase):
    def write(self, root, module, tests=3, skipped=0, failed=0):
        d = root / module / "build" / "test-results" / "actualTaskName"
        d.mkdir(parents=True, exist_ok=True)
        (d / "TEST-example.xml").write_text(
            f'<testsuite tests="{tests}" skipped="{skipped}" failures="{failed}" errors="0"/>')

    def test_requires_real_tests_for_both_modules_without_assuming_variant_name(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            self.write(root, "common")
            self.write(root, "rtmp", tests=4, skipped=1)
            self.assertEqual(verify_test_reports(root), {"common": 3, "rtmp": 3})

    def test_missing_skipped_and_failed_reports_rejected(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            self.write(root, "common")
            with self.assertRaises(ValueError):
                verify_test_reports(root)
            self.write(root, "rtmp", tests=3, skipped=3)
            with self.assertRaises(ValueError):
                verify_test_reports(root)
            self.write(root, "rtmp", failed=1)
            with self.assertRaises(ValueError):
                verify_test_reports(root)
