"""Readiness admission policy without a network or live database."""
import unittest

from backend.mobster.runtime_preflight import readiness_result


class RuntimeReadinessTests(unittest.TestCase):
    all_ready = dict(database=True, schema=True, storage=True, passkeys=True,
                     restricted_role=True)

    def test_ready_with_actual_restricted_role(self):
        status, payload = readiness_result(**self.all_ready, require_restricted_role=True)
        self.assertEqual(status, "200 OK")
        self.assertEqual(payload["status"], "ready")
        self.assertTrue(all(payload["dependencies"].values()))

    def test_portable_refuses_role_drift_even_if_other_dependencies_pass(self):
        status, payload = readiness_result(**dict(self.all_ready, restricted_role=False),
                                           require_restricted_role=True)
        self.assertEqual(status, "503 Service Unavailable")
        self.assertEqual(payload["status"], "not_ready")
        self.assertFalse(payload["dependencies"]["restrictedRuntime"])
        self.assertTrue(payload["dependencies"]["database"])

    def test_existing_render_policy_without_strict_flag_is_unchanged(self):
        status, payload = readiness_result(**dict(self.all_ready, restricted_role=False))
        self.assertEqual(status, "200 OK")
        self.assertFalse(payload["dependencies"]["restrictedRuntime"])

    def test_all_existing_dependency_failures_block_both_modes(self):
        for missing in ("database", "schema", "storage", "passkeys"):
            for strict in (False, True):
                with self.subTest(missing=missing, strict=strict):
                    status, payload = readiness_result(**dict(self.all_ready, **{missing: False}),
                                                       require_restricted_role=strict)
                    self.assertEqual(status, "503 Service Unavailable")
                    self.assertEqual(payload["status"], "not_ready")

    def test_non_boolean_diagnostic_cannot_admit_portable_runtime(self):
        status, payload = readiness_result(**dict(self.all_ready, restricted_role="false"),
                                           require_restricted_role=True)
        self.assertEqual(status, "503 Service Unavailable")
        self.assertFalse(payload["dependencies"]["restrictedRuntime"])


if __name__ == "__main__":
    unittest.main()
