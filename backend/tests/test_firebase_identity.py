import unittest
from unittest.mock import patch

from mobster.firebase_identity import (
    FirebaseIdentityVerifier, FirebaseTokenError, firebase_account_identity,
)


class FirebaseIdentityTests(unittest.TestCase):
    def test_account_identity_is_stable_and_uid_scoped(self):
        first = firebase_account_identity("firebase-user-1")
        self.assertEqual(first, firebase_account_identity("firebase-user-1"))
        self.assertNotEqual(first[0], firebase_account_identity("firebase-user-2")[0])
        self.assertTrue(first[1].startswith("m_"))
        self.assertLessEqual(len(first[1]), 32)

    def test_verifies_expected_project_and_returns_uid(self):
        verifier = FirebaseIdentityVerifier("mobster-cac5b", request=object())
        claims = {
            "iss": "https://securetoken.google.com/mobster-cac5b",
            "aud": "mobster-cac5b", "sub": "firebase-user-1",
            "name": "Mobster Member", "firebase": {"sign_in_provider": "phone"},
        }
        with patch("mobster.firebase_identity.id_token.verify_token", return_value=claims):
            self.assertEqual(verifier.verify("x" * 30), ("firebase-user-1", "Mobster Member"))

    def test_rejects_wrong_project_issuer(self):
        verifier = FirebaseIdentityVerifier("mobster-cac5b", request=object())
        claims = {
            "iss": "https://securetoken.google.com/other-project",
            "aud": "mobster-cac5b", "sub": "firebase-user-1",
            "firebase": {"sign_in_provider": "phone"},
        }
        with patch("mobster.firebase_identity.id_token.verify_token", return_value=claims):
            with self.assertRaises(FirebaseTokenError):
                verifier.verify("x" * 30)

    def test_rejects_anonymous_identity(self):
        verifier = FirebaseIdentityVerifier("mobster-cac5b", request=object())
        claims = {
            "iss": "https://securetoken.google.com/mobster-cac5b",
            "aud": "mobster-cac5b", "sub": "firebase-user-1",
            "firebase": {"sign_in_provider": "anonymous"},
        }
        with patch("mobster.firebase_identity.id_token.verify_token", return_value=claims):
            with self.assertRaises(FirebaseTokenError):
                verifier.verify("x" * 30)

    def test_refresh_time_is_not_recent_authentication(self):
        verifier = FirebaseIdentityVerifier("mobster-cac5b", request=object())
        claims = {
            "iss": "https://securetoken.google.com/mobster-cac5b",
            "aud": "mobster-cac5b", "sub": "firebase-user-1",
            "iat": 1000, "auth_time": 600,
            "firebase": {"sign_in_provider": "password"},
        }
        with patch("mobster.firebase_identity.time.time", return_value=1000), \
                patch("mobster.firebase_identity.id_token.verify_token", return_value=claims):
            with self.assertRaises(FirebaseTokenError):
                verifier.verify("x" * 30, require_recent=True)

    def test_fresh_authentication_allows_transfer(self):
        verifier = FirebaseIdentityVerifier("mobster-cac5b", request=object())
        claims = {
            "iss": "https://securetoken.google.com/mobster-cac5b",
            "aud": "mobster-cac5b", "sub": "firebase-user-1", "auth_time": 950,
            "firebase": {"sign_in_provider": "password"},
        }
        with patch("mobster.firebase_identity.time.time", return_value=1000), \
                patch("mobster.firebase_identity.id_token.verify_token", return_value=claims):
            self.assertEqual(verifier.verify("x" * 30, require_recent=True),
                             ("firebase-user-1", None))

    def test_rejects_bad_token_before_verification(self):
        verifier = FirebaseIdentityVerifier("mobster-cac5b", request=object())
        with self.assertRaises(FirebaseTokenError):
            verifier.verify("bad")


if __name__ == "__main__":
    unittest.main()

 
class _MappingCursor:
    def __init__(self, connection):
        self.connection = connection
        self._one = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params=None):
        self.connection.calls.append((query, params))
        if "SELECT account_id FROM mobster_firebase_identity" in query:
            self.connection.identity_lookups += 1
            self._one = self.connection.existing_identity if self.connection.identity_lookups == 1 else (self.connection.expected_account_id,)
        elif "SELECT account_status FROM fluxhub_account" in query:
            self._one = ("active",)
        else:
            self._one = None

    def fetchone(self):
        return self._one


class _MappingConnection:
    def __init__(self, existing_identity=None):
        self.calls = []
        self.identity_lookups = 0
        self.existing_identity = existing_identity
        self.expected_account_id = None

    def cursor(self):
        return _MappingCursor(self)


class FirebaseAccountMappingTests(unittest.TestCase):
    def test_new_firebase_identity_creates_stable_mobster_account(self):
        from mobster.firebase_identity import resolve_mobster_account_id
        expected_id, generated_username = firebase_account_identity("firebase-user-1")
        connection = _MappingConnection()
        connection.expected_account_id = expected_id
        resolved = resolve_mobster_account_id(connection, "firebase-user-1", "Initial Name")
        self.assertEqual(resolved, str(expected_id))
        sql = "\n".join(query for query, _ in connection.calls)
        self.assertIn("INSERT INTO fluxhub_account", sql)
        self.assertIn("INSERT INTO mobster_firebase_identity", sql)
        self.assertIn("last_seen_at = now()", sql)
        self.assertNotIn("UPDATE fluxhub_account", sql)
        self.assertIn(generated_username, str(connection.calls))

    def test_phone_gate_denies_new_legacy_mapping_but_allows_existing(self):
        from mobster.firebase_identity import resolve_mobster_account_id, FirebaseTokenError
        absent = _MappingConnection()
        with self.assertRaises(FirebaseTokenError):
            resolve_mobster_account_id(absent, "firebase-user-1", allow_create=False)
        self.assertFalse(any("INSERT INTO fluxhub_account" in query for query, _ in absent.calls))
        existing_id = firebase_account_identity("firebase-user-1")[0]
        existing = _MappingConnection(existing_identity=(existing_id,))
        self.assertEqual(resolve_mobster_account_id(existing, "firebase-user-1", allow_create=False), str(existing_id))

    def test_existing_firebase_identity_does_not_overwrite_mobster_profile(self):
        from mobster.firebase_identity import resolve_mobster_account_id
        existing_id = firebase_account_identity("firebase-user-1")[0]
        connection = _MappingConnection(existing_identity=(existing_id,))
        connection.expected_account_id = existing_id
        resolved = resolve_mobster_account_id(connection, "firebase-user-1", "New Firebase Name")
        self.assertEqual(resolved, str(existing_id))
        sql = "\n".join(query for query, _ in connection.calls)
        self.assertNotIn("INSERT INTO fluxhub_account", sql)
        self.assertNotIn("UPDATE fluxhub_account", sql)
        self.assertIn("last_seen_at = now()", sql)
