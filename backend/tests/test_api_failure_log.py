import json
import logging
import unittest

from mobster.api_failure_log import failure_event, log_failure
from mobster.db_pool import DatabasePoolUnavailable


class FailureLogTests(unittest.TestCase):
    def test_redacts_path_exception_and_arbitrary_method(self):
        request_id = "11111111-1111-4111-8111-111111111111"
        profile_id = "22222222-2222-4222-8222-222222222222"
        logger = logging.getLogger("test.api.failure")
        try:
            raise RuntimeError("postgres://secret-user:secret-password@host/private")
        except RuntimeError as exc:
            with self.assertLogs(logger, level="ERROR") as logs:
                log_failure(logger, request_id, "ATTACKER-METHOD",
                            "/community/profiles/" + profile_id, exc)
        record = logs.records[0]
        self.assertIsNone(record.exc_info)
        self.assertIsNone(record.stack_info)
        message = record.getMessage()
        self.assertNotIn("secret", message)
        self.assertNotIn(profile_id, message)
        self.assertNotIn("ATTACKER", message)
        data = json.loads(message.split(" ", 1)[1])
        self.assertEqual(data, {"event": "api_unhandled", "request_id": request_id,
                                "method": "OTHER", "route": "/community/profiles/:id",
                                "category": "unexpected"})

    def test_static_labels_and_fixed_categories(self):
        for exc, category in [(DatabasePoolUnavailable("secret"), "database_checkout"),
                              (TimeoutError("secret"), "timeout"), (OSError("secret"), "io")]:
            event = failure_event("not-a-generated-id", "GET", "/feed", exc)
            self.assertEqual(event["route"], "/feed")
            self.assertEqual(event["category"], category)
            self.assertIsNone(event["request_id"])
        self.assertEqual(failure_event("private-id", "GET", "/private/secret?token=secret",
                                       RuntimeError())["route"], "other")

    def test_logging_failure_is_nonfatal(self):
        class BrokenHandler:
            def error(self, *args, **kwargs):
                raise RuntimeError("failed log sink")
        log_failure(BrokenHandler(), "unknown", "GET", "/feed", RuntimeError("secret"))
