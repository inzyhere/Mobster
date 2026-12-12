import unittest
from unittest.mock import MagicMock, patch
from backend.mobster.upload_outbox_worker import UploadOutboxWorker, InvalidScanEvidence

JOB = ("11111111-1111-4111-8111-111111111111", None, None, {}, 3)


class UploadLeaseRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value
        self.worker = UploadOutboxWorker(lambda: self.conn, MagicMock(),
                                         worker_id="worker", lease_seconds=90)

    def test_renewal_is_fenced_and_uses_separate_transaction(self):
        self.cur.rowcount = 1
        self.assertTrue(self.worker._renew_claim(JOB))
        sql, args = self.cur.execute.call_args.args
        self.assertIn("attempts = %s", sql)
        self.assertIn("lease_until > clock_timestamp()", sql)
        self.assertEqual(args, (90, JOB[0], "worker", 3))
        self.conn.commit.assert_called_once()
        self.conn.close.assert_called_once()

    def test_renewal_never_revives_lost_lease(self):
        self.cur.rowcount = 0
        self.assertFalse(self.worker._renew_claim(JOB))

    def test_initial_lease_loss_prevents_external_work(self):
        with patch.object(self.worker, "_renew_claim", return_value=False):
            with self.assertRaises(InvalidScanEvidence):
                with self.worker._keep_claim(JOB):
                    self.fail("lost claim must not execute work")

    def test_heartbeat_stops_after_operation(self):
        with patch.object(self.worker, "_renew_claim", return_value=True) as renew:
            with self.worker._keep_claim(JOB):
                pass
            renew.assert_called_once_with(JOB)

    def test_exhausted_recovery_is_bounded_and_fail_closed(self):
        self.cur.rowcount = 2
        self.assertEqual(self.worker.recover_exhausted(limit=20), 2)
        sql, args = self.cur.execute.call_args.args
        self.assertEqual(args, (8, 20))
        self.assertIn("FOR UPDATE SKIP LOCKED", sql)
        self.assertIn("attempts >= %s", sql)
        self.assertIn("retry_budget_exhausted", sql)
        self.assertIn("'infinity'::timestamptz", sql)
        self.assertNotIn("safety_state = 'clean'", sql)
        self.conn.commit.assert_called_once()

    def test_defer_does_not_modify_reclaimed_job(self):
        self.cur.rowcount = 0
        result = self.worker._defer(self.conn, JOB, "scanner_error")
        self.assertEqual(result, {"processed": False, "state": "lease_lost"})
        self.conn.rollback.assert_called_once()
