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

    def test_rejects_bad_token_before_verification(self):
        verifier = FirebaseIdentityVerifier("mobster-cac5b", request=object())
        with self.assertRaises(FirebaseTokenError):
            verifier.verify("bad")


if __name__ == "__main__":
    unittest.main()
