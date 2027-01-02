import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call

from deploy.selfhost.release_guard import release, verified_receipt, ReleaseGuardError

OLD = "sha256:" + "a" * 64
NEW = "sha256:" + "b" * 64
FINGERPRINT = "1" * 64
LEDGER = "2" * 64


class ReleaseGuardTests(unittest.TestCase):
    def host(self, health, ledger=None):
        host = Mock()
        host.health.side_effect = health
        host.ledger.side_effect = ledger or [LEDGER, LEDGER, LEDGER]
        return host

    def test_healthy_candidate_commits_code_only(self):
        host = self.host([True, True])
        self.assertEqual(release(host, OLD, NEW, FINGERPRINT), "candidate_ready")
        host.preflight.assert_called_once_with(OLD, NEW, FINGERPRINT)
        host.switch.assert_called_once_with(NEW)
        self.assertEqual(host.health.call_args_list, [call(OLD), call(NEW)])

    def test_failed_candidate_rolls_back_once(self):
        host = self.host([True, False, True])
        self.assertEqual(release(host, OLD, NEW, FINGERPRINT), "previous_restored")
        self.assertEqual(host.switch.call_args_list, [call(NEW), call(OLD)])

    def test_candidate_start_failure_still_checks_ledger_before_rollback(self):
        host = self.host([True, True])
        host.switch.side_effect = [RuntimeError("fixture start failure"), None]
        self.assertEqual(release(host, OLD, NEW, FINGERPRINT), "previous_restored")
        self.assertEqual(host.switch.call_args_list, [call(NEW), call(OLD)])

    def test_changed_or_unreadable_ledger_blocks_rollback(self):
        for ledger in ([LEDGER, "3"*64], [LEDGER, RuntimeError("fixture")]):
            host = self.host([True, False], ledger)
            with self.assertRaisesRegex(ReleaseGuardError, "automatic rollback forbidden"):
                release(host, OLD, NEW, FINGERPRINT)
            host.switch.assert_called_once_with(NEW)

    def test_healthy_candidate_with_changed_ledger_is_not_success(self):
        host = self.host([True, True], [LEDGER, "3"*64])
        with self.assertRaises(ReleaseGuardError):
            release(host, OLD, NEW, FINGERPRINT)
        host.switch.assert_called_once_with(NEW)

    def test_unhealthy_baseline_and_missing_compatibility_never_switch(self):
        host = self.host([False])
        with self.assertRaises(ReleaseGuardError):
            release(host, OLD, NEW, FINGERPRINT)
        host.switch.assert_not_called()
        host = self.host([True])
        host.preflight.side_effect = ReleaseGuardError("compatibility failed")
        with self.assertRaises(ReleaseGuardError):
            release(host, OLD, NEW, FINGERPRINT)
        host.switch.assert_not_called()

    def test_failed_rollback_has_no_retry_loop(self):
        host = self.host([True, False, False])
        with self.assertRaisesRegex(ReleaseGuardError, "operator recovery required"):
            release(host, OLD, NEW, FINGERPRINT)
        self.assertEqual(host.switch.call_args_list, [call(NEW), call(OLD)])

    def test_receipt_private_and_exact(self):
        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / "receipt.json"
            data = {"previous_image": OLD, "candidate_image": NEW,
                    "migration_fingerprint": FINGERPRINT, "isolated_contract_verified": True,
                    "backward_compatible_writes": True}
            p.write_text(json.dumps(data))
            p.chmod(0o600)
            self.assertEqual(verified_receipt(p, OLD, NEW), FINGERPRINT)
            data["backward_compatible_writes"] = False
            p.write_text(json.dumps(data))
            with self.assertRaises(ReleaseGuardError):
                verified_receipt(p, OLD, NEW)
            data["backward_compatible_writes"] = True
            p.write_text(json.dumps(data))
            p.chmod(0o644)
            with self.assertRaises(ReleaseGuardError):
                verified_receipt(p, OLD, NEW)
            p.chmod(0o600)
            link = Path(root) / "link"
            link.symlink_to(p)
            with self.assertRaises(OSError):
                verified_receipt(link, OLD, NEW)
