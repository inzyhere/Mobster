import unittest
from unittest.mock import MagicMock, patch

from backend.mobster.auth_service import InvalidAuthInput
from backend.mobster.signup_privacy import private_signup_available, validate_signup_mode, write_signup_privacy

FLAGS = {"MOBSTER_ACCOUNT_PRIVACY_ENABLED": "true", "MOBSTER_FOLLOW_APPROVAL_ENABLED": "true",
         "MOBSTER_PRIVATE_DELIVERY_VERIFIED_ENABLED": "true",
         "MOBSTER_PRIVATE_ORIGINAL_GATEWAY_ENABLED": "true",
         "MOBSTER_PRIVATE_MEDIA_ORIGIN": "https://media.example",
         "MOBSTER_PRIVATE_PROVIDER_READ_MONTHLY_BYTES": "10000000",
         "MOBSTER_PRIVATE_EGRESS_MONTHLY_BYTES": "10000000",
         "MOBSTER_PRIVATE_ORIGIN_OPERATIONS_MONTHLY_BYTES": "100"}


class SignupPrivacyTests(unittest.TestCase):
    def test_private_fails_closed_and_public_needs_no_schema(self):
        c = MagicMock()
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(private_signup_available(c))
            write_signup_privacy(c, "new", "public")
            with self.assertRaises(InvalidAuthInput):
                validate_signup_mode(c, "private")
            c.execute.assert_not_called()

    def test_private_needs_runtime_rls(self):
        c = MagicMock()
        c.fetchone.return_value = (False,)
        with patch.dict("os.environ", FLAGS, clear=True), patch("backend.mobster.feature_activation.active",return_value=True), patch("backend.mobster.runtime_preflight.inspect_runtime",return_value={"ready":False}):
            self.assertFalse(private_signup_available(c))
            with self.assertRaises(InvalidAuthInput):
                write_signup_privacy(c, "new", "private")
        self.assertNotIn("INSERT", str(c.execute.call_args_list))

    def test_private_atomic_row_and_strict_mode(self):
        c = MagicMock()
        c.fetchone.return_value = (True,)
        with patch.dict("os.environ", FLAGS, clear=True), patch("backend.mobster.feature_activation.active",return_value=True), patch("backend.mobster.runtime_preflight.inspect_runtime",return_value={"ready":True}):
            write_signup_privacy(c, "new", "private")
            self.assertIn("INSERT INTO mobster_account_privacy", c.execute.call_args.args[0])
            self.assertEqual(c.execute.call_args.args[1], ("new",))
            for bad in (None, True, "PRIVATE", [], "friends"):
                with self.assertRaises(InvalidAuthInput):
                    validate_signup_mode(c, bad)

    def test_database_disabled_prevents_private_with_valid_operational_flags(self):
        c = MagicMock()
        with patch.dict("os.environ", FLAGS, clear=True), patch("backend.mobster.feature_activation.active",return_value=False):
            self.assertFalse(private_signup_available(c))
            with self.assertRaises(InvalidAuthInput):
                write_signup_privacy(c,"new","private")
            c.execute.assert_not_called()
