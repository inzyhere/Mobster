import secrets
import unittest
import uuid
from urllib.parse import parse_qs, urlsplit

from cryptography.exceptions import InvalidTag
from mobster.factor_crypto import (
    FactorKeyring, SealedSeed, _hotp, matching_unused_step, new_seed,
    provisioning_uri, new_recovery_code, recovery_digest, recovery_matches,
)

# RFC 6238 Appendix B public test seed; never a production secret.
RFC_SEED = b"12345678901234567890"


class FactorCryptoTests(unittest.TestCase):
    def test_rfc6238_sha1_vectors(self):
        cases = [(59, "94287082"), (1111111109, "07081804"),
                 (1111111111, "14050471"), (1234567890, "89005924"),
                 (2000000000, "69279037"), (20000000000, "65353130")]
        for timestamp, expected in cases:
            with self.subTest(timestamp=timestamp):
                self.assertEqual(_hotp(RFC_SEED, timestamp // 30, 8), expected)
                self.assertEqual(_hotp(RFC_SEED, timestamp // 30), expected[-6:])

    def test_bounded_clock_and_strict_replay(self):
        code = _hotp(RFC_SEED, 100)
        self.assertEqual(matching_unused_step(RFC_SEED, code, unix_seconds=3000, last_step=99), 100)
        self.assertIsNone(matching_unused_step(RFC_SEED, code, unix_seconds=3000, last_step=100))
        self.assertEqual(matching_unused_step(RFC_SEED, code, unix_seconds=3030, last_step=99), 100)
        self.assertEqual(matching_unused_step(RFC_SEED, code, unix_seconds=2970, last_step=99), 100)
        self.assertIsNone(matching_unused_step(RFC_SEED, code, unix_seconds=3060, last_step=99))
        self.assertIsNone(matching_unused_step(RFC_SEED, code, unix_seconds=2940, last_step=99))

    def test_malformed_code_not_coerced(self):
        for code in ("12345", "1234567", "１２３４５６", 123456, "123 56", None):
            self.assertIsNone(matching_unused_step(RFC_SEED, code, unix_seconds=59, last_step=-1))

    def test_provisioning_purpose_and_parameters(self):
        consumer = urlsplit(provisioning_uri(RFC_SEED, "synthetic", "consumer"))
        operator = urlsplit(provisioning_uri(RFC_SEED, "synthetic", "operator"))
        self.assertEqual(consumer.scheme, "otpauth")
        self.assertEqual(consumer.netloc, "totp")
        params = parse_qs(consumer.query)
        self.assertEqual(params["algorithm"], ["SHA1"])
        self.assertEqual(params["digits"], ["6"])
        self.assertEqual(params["period"], ["30"])
        self.assertEqual(params["issuer"], ["Mobster"])
        self.assertEqual(parse_qs(operator.query)["issuer"], ["Mobster Admin"])
        with self.assertRaises(ValueError):
            provisioning_uri(RFC_SEED, "a:b", "consumer")
        self.assertNotEqual(new_seed(), new_seed())

    def test_seed_binding_and_rotation(self):
        key1, key2 = secrets.token_bytes(32), secrets.token_bytes(32)
        a, f = uuid.uuid4(), uuid.uuid4()
        ctx = dict(account_id=a, factor_id=f, purpose="consumer")
        old = FactorKeyring({"old": key1}, "old")
        value = old.seal(RFC_SEED, **ctx)
        self.assertNotIn(RFC_SEED, value.ciphertext)
        self.assertNotEqual(value.nonce, old.seal(RFC_SEED, **ctx).nonce)
        rotated = FactorKeyring({"old": key1, "new": key2}, "new")
        self.assertEqual(rotated.open(value, **ctx), RFC_SEED)
        self.assertEqual(rotated.seal(RFC_SEED, **ctx).key_id, "new")
        for changed in (dict(ctx, purpose="operator"), dict(ctx, account_id=uuid.uuid4()),
                        dict(ctx, factor_id=uuid.uuid4())):
            with self.assertRaises(InvalidTag):
                rotated.open(value, **changed)
        altered = SealedSeed(value.key_id, value.nonce, value.ciphertext[:-1] + bytes([value.ciphertext[-1] ^ 1]))
        with self.assertRaises(InvalidTag):
            rotated.open(altered, **ctx)
        with self.assertRaises(ValueError):
            FactorKeyring({"new": key2}, "new").open(value, **ctx)

    def test_recovery_code_salted_and_not_guessable(self):
        code = new_recovery_code()
        salt1, salt2 = secrets.token_bytes(16), secrets.token_bytes(16)
        digest = recovery_digest(code, salt1)
        self.assertEqual(len(code), 32)
        self.assertNotEqual(digest, recovery_digest(code, salt2))
        self.assertTrue(recovery_matches(code, salt1, digest))
        self.assertFalse(recovery_matches(new_recovery_code(), salt1, digest))
        self.assertFalse(recovery_matches("invalid", salt1, digest))
