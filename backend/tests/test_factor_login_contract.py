"""Offline contract checks complement real database/API integration tests."""
import base64
import json
import unittest
from unittest.mock import MagicMock, patch

from mobster.factor_login import (
    ConsumerFactorLogin, FactorRequired, FactorUnavailable,
    configured_factor_login, issue_primary_or_challenge,
)


class FactorLoginContract(unittest.TestCase):
    def test_default_config_and_invalid_keyring_fail_closed(self):
        self.assertIsNone(configured_factor_login({}))
        with self.assertRaises(FactorUnavailable) as err:
            configured_factor_login({"MOBSTER_FACTOR_KEYRING_JSON":"DO_NOT_LOG_THIS",
                                    "MOBSTER_FACTOR_ACTIVE_KEY_ID":"test"})
        self.assertNotIn("DO_NOT_LOG_THIS",str(err.exception))
        self.assertIsInstance(configured_factor_login({
            "MOBSTER_FACTOR_KEYRING_JSON":json.dumps({"test":base64.b64encode(b"x"*32).decode()}),
            "MOBSTER_FACTOR_ACTIVE_KEY_ID":"test"}),ConsumerFactorLogin)

    def test_active_factor_does_not_call_normal_session_issuance(self):
        conn, cur = MagicMock(), MagicMock()
        coordinator=MagicMock()
        with patch("mobster.factor_login.active_consumer_factor",return_value="synthetic"), \
             patch("mobster.auth_service.PasswordAuthService._issue_session") as issue:
            with self.assertRaises(FactorRequired):
                issue_primary_or_challenge(conn,cur,"account",None,coordinator,False)
            with self.assertRaises(FactorUnavailable):
                issue_primary_or_challenge(conn,cur,"account",None,None,True)
            coordinator.begin.return_value={"mfaRequired":True}
            self.assertEqual(issue_primary_or_challenge(conn,cur,"account",None,coordinator,True),
                             ({"mfaRequired":True},None))
            issue.assert_not_called()
            coordinator.begin.assert_called_once_with(conn,"account")

    def test_no_factor_preserves_existing_session(self):
        conn,cur=MagicMock(),MagicMock()
        with patch("mobster.factor_login.active_consumer_factor",return_value=None), \
             patch("mobster.auth_service.PasswordAuthService._issue_session",return_value=({"accessToken":"synthetic"},"session")) as issue:
            self.assertEqual(issue_primary_or_challenge(conn,cur,"account",None,None,False),
                             ({"accessToken":"synthetic"},"session"))
            issue.assert_called_once_with(cur,"account",None)

    def test_missing_opaque_values_never_query_or_mint(self):
        conn=MagicMock()
        store=MagicMock()
        service=ConsumerFactorLogin(store)
        self.assertIsNone(service.complete(conn,"short","other","123456"))
        conn.cursor.assert_not_called()
        store.verify.assert_not_called()
