import sys
import unittest

sys.path.insert(0, "app/src/main/python")

from download_range_policy import is_retryable_range_status


class DownloadRangePolicyTests(unittest.TestCase):
    def test_temporary_network_and_server_statuses_are_retryable(self):
        for status in (408, 425, 429, 500, 502, 503, 504, 599):
            with self.subTest(status=status):
                self.assertTrue(is_retryable_range_status(status))

    def test_permanent_or_non_error_statuses_are_not_retryable(self):
        for status in (200, 206, 301, 400, 401, 403, 404, 416):
            with self.subTest(status=status):
                self.assertFalse(is_retryable_range_status(status))

    def test_invalid_status_values_fail_closed(self):
        for status in (None, "", "bad", object()):
            with self.subTest(status=status):
                self.assertFalse(is_retryable_range_status(status))


if __name__ == "__main__":
    unittest.main()
