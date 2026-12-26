from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

from backend.mobster.upload_maintenance_relay import UploadMaintenanceRelay
from backend.mobster.storage_lifecycle import run_staging_maintenance

ENABLED = {"MOBSTER_ENABLE_STAGING_CLEANUP": "true"}


class UploadMaintenanceRelayTests(TestCase):
    def setUp(self):
        self.connect = MagicMock()
        self.storage = Mock()
        self.relay = UploadMaintenanceRelay(self.connect, self.storage, env=ENABLED.copy())

    def test_only_complete_successful_authenticated_upload_or_account_request_wakes(self):
        self.relay.wake = Mock()
        def app(environ, start_response):
            start_response(environ.get("test.status", "200 OK"), [])
            return [b"response"]
        handler = self.relay.wrap(app)
        for path, auth, status in [
            ("/health", "Bearer ignored", "200 OK"),
            ("/ready", "Bearer ignored", "200 OK"),
            ("/v1/feed", "Bearer ignored", "200 OK"),
            ("/v1/me/profile", "", "200 OK"),
            ("/v1/me/profile", "Bearer invalid", "401 Unauthorized"),
            ("/v1/uploads", "Bearer valid", "500 Internal Server Error"),
        ]:
            self.assertEqual(list(handler({"PATH_INFO": path, "HTTP_AUTHORIZATION": auth,
                                           "test.status": status}, Mock())), [b"response"])
        self.relay.wake.assert_not_called()
        response = handler({"PATH_INFO": "/v1/me/profile", "HTTP_AUTHORIZATION": "Bearer valid"}, Mock())
        self.relay.wake.assert_not_called()
        self.assertEqual(next(response), b"response")
        self.relay.wake.assert_not_called()
        self.assertEqual(list(response), [])
        self.relay.wake.assert_called_once()

    def test_interrupted_response_does_not_wake(self):
        self.relay.wake = Mock()
        def app(environ, start_response):
            start_response("200 OK", [])
            return iter([b"first", b"second"])
        response = self.relay.wrap(app)({"PATH_INFO": "/v1/uploads", "HTTP_AUTHORIZATION": "Bearer x"}, Mock())
        self.assertEqual(next(response), b"first")
        response.close()
        self.relay.wake.assert_not_called()

    @patch("backend.mobster.upload_maintenance_relay.threading.Thread")
    def test_disabled_missing_storage_and_overlap_do_not_start_thread(self, thread):
        for relay in (UploadMaintenanceRelay(self.connect, self.storage, env={}),
                      UploadMaintenanceRelay(self.connect, None, env=ENABLED)):
            relay.wake()
        thread.assert_not_called()
        self.relay.wake()
        self.relay.wake()
        thread.assert_called_once()
        thread.return_value.start.assert_called_once()
        self.connect.assert_not_called()

    @patch("backend.mobster.upload_maintenance_relay.time.monotonic", return_value=100)
    @patch("backend.mobster.upload_maintenance_relay.run_staging_maintenance")
    def test_successful_cycle_is_bounded_and_throttled(self, run, monotonic):
        run.return_value = {"expired": 1, "post_cleaned": 1, "cleaned": 2,
                            "skipped": 0, "errors": []}
        self.relay._running = True
        self.relay._drain()
        db = self.connect.return_value.__enter__.return_value
        run.assert_called_once_with(db, self.storage, limit=2)
        self.assertEqual(self.relay._next, 100 + self.relay.INTERVAL_SECONDS)
        self.assertFalse(self.relay._running)
        self.connect.return_value.__exit__.assert_called_once()

    @patch("backend.mobster.upload_maintenance_relay.time.monotonic", return_value=100)
    @patch("backend.mobster.upload_maintenance_relay.run_staging_maintenance")
    def test_partial_failure_retries_on_later_demand(self, run, monotonic):
        run.return_value = {"expired": 0, "post_cleaned": None, "cleaned": 2,
                            "skipped": 0, "errors": ["cleanup_post_drafts"]}
        self.relay._running = True
        self.relay._drain()
        self.assertEqual(self.relay._next, 100 + self.relay.RETRY_SECONDS)
        self.assertFalse(self.relay._running)


class SharedMaintenanceTests(TestCase):
    @patch("backend.mobster.storage_lifecycle.cleanup_abandoned",
           return_value={"cleaned": 2, "skipped": 0})
    @patch("backend.mobster.storage_lifecycle.cleanup_post_drafts", side_effect=RuntimeError("provider unavailable"))
    @patch("backend.mobster.storage_lifecycle.expire_post_drafts", return_value=1)
    def test_provider_failure_retains_failed_lane_and_runs_other_cleanup(self, expire, post, abandoned):
        db, storage = MagicMock(), Mock()
        result = run_staging_maintenance(db, storage, limit=2)
        expire.assert_called_once_with(db, limit=2)
        db.commit.assert_called_once()
        post.assert_called_once_with(db, storage, limit=2)
        db.rollback.assert_called_once()
        abandoned.assert_called_once_with(db, storage, limit=2)
        self.assertEqual(result, {"expired": 1, "post_cleaned": None, "cleaned": 2,
                                  "skipped": 0, "errors": ["cleanup_post_drafts"]})
