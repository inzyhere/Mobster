import unittest
from unittest.mock import MagicMock, patch
from mobster.worker_readiness import check_worker_dependencies, tools_ready


class WorkerReadinessTests(unittest.TestCase):
    @patch("mobster.worker_readiness.migration_status", return_value={"ready": False})
    def test_pending_schema_blocks_worker(self, status):
        connection, storage = MagicMock(), MagicMock()
        result = check_worker_dependencies(connection, storage)
        self.assertFalse(result["ready"])
        self.assertTrue(result["bucketReachable"])
        connection.commit.assert_not_called()

    @patch("mobster.worker_readiness.migration_status", return_value={"ready": True})
    def test_bucket_failure_blocks_worker(self, status):
        storage = MagicMock()
        storage.client.head_bucket.side_effect = RuntimeError("not available")
        self.assertFalse(check_worker_dependencies(MagicMock(), storage)["ready"])

    def test_unavailable_scanner_does_not_pass_preflight(self):
        scanner, extractor = MagicMock(), MagicMock()
        scanner.preflight.return_value = False
        extractor.preflight.return_value = True
        self.assertFalse(tools_ready(scanner, extractor))
        scanner.preflight.return_value = True
        self.assertTrue(tools_ready(scanner, extractor))

    def test_preflight_exception_fails_closed(self):
        scanner = MagicMock()
        scanner.preflight.side_effect = RuntimeError("unavailable")
        self.assertFalse(tools_ready(scanner, MagicMock()))
