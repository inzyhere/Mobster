"""Native account contract against a fresh PostgreSQL schema and real WebAuthn verification.

Set MOBSTER_AUTH_TEST_DATABASE_URL to a disposable PostgreSQL database to run.
"""
import base64
import hashlib
import json
import os
import secrets
import unittest
import uuid

import cbor2
import psycopg
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from psycopg import sql

from backend.mobster.auth_service import InvalidCredentials, PasswordAuthService
from backend.mobster.creator_profile_service import claim_account_username, username_availability
from backend.mobster.firebase_identity import resolve_mobster_account_id
from backend.mobster.migrations import apply_migrations
from backend.mobster.passkey_service import InvalidPasskey, PasskeyAuthService, PasskeyConflict
from backend.mobster.passkey_config import android_origin, assetlinks_payload, configured_passkey_service


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class TestAuthenticator:
    """Generate normal registration and assertion responses for the test RP."""
    rp = "mobster.example"

    def __init__(self, origin=None):
        self.origin = origin or "https://" + self.rp
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.id = secrets.token_bytes(32)
        self.count = 0

    def response(self, options, registration):
        public = options["publicKey"]
        kind = "webauthn.create" if registration else "webauthn.get"
        client = json.dumps({"type": kind, "origin": self.origin, "challenge": public["challenge"]}).encode()
        self.count += 1
        auth_data = hashlib.sha256(self.rp.encode()).digest() + bytes([69 if registration else 5]) + self.count.to_bytes(4, "big")
        reply = {"clientDataJSON": b64(client)}
        if registration:
            self.handle = public["user"]["id"]
            point = self.key.public_key().public_numbers()
            cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: point.x.to_bytes(32, "big"), -3: point.y.to_bytes(32, "big")})
            auth_data += bytes(16) + len(self.id).to_bytes(2, "big") + self.id + cose
            reply["attestationObject"] = b64(cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data}))
        else:
            signature = self.key.sign(auth_data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
            reply.update(authenticatorData=b64(auth_data), signature=b64(signature), userHandle=self.handle)
        return {"rawId": b64(self.id), "id": b64(self.id), "type": "public-key", "response": reply}


@unittest.skipUnless(os.environ.get("MOBSTER_AUTH_TEST_DATABASE_URL"), "requires disposable PostgreSQL")
class NativeAccountsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.connection = psycopg.connect(os.environ["MOBSTER_AUTH_TEST_DATABASE_URL"])
        schema = sql.Identifier("native_auth_test_" + uuid.uuid4().hex)
        cls.connection.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        cls.connection.execute(sql.SQL("SET search_path TO {}").format(schema))
        cls.connection.commit()

        def clean():
            cls.connection.rollback()
            cls.connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
            cls.connection.commit()
            cls.connection.close()

        cls.addClassCleanup(clean)
        apply_migrations(cls.connection)
        cls.passwords = PasswordAuthService()
        cls.passkeys = PasskeyAuthService(rp_id=TestAuthenticator.rp, rp_name="Mobster",
                                         expected_origins=["https://" + TestAuthenticator.rp])

    def setUp(self):
        self.device = TestAuthenticator()
        self.addCleanup(self.connection.rollback)

    def signup(self, existing=None):
        options = self.passkeys.begin_signup(self.connection, existing)
        self.assertNotIn("accessToken", options)
        if not existing:
            result = self.connection.execute("SELECT count(*) FROM fluxhub_account WHERE account_id = %s",
                                             (options["challengeId"],)).fetchone()
            self.assertEqual(result[0], 0)
        return self.passkeys.complete_registration(
            self.connection, existing, None, options["challengeId"], self.device.response(options, True),
            purpose="migration" if existing else "signup",
        )

    def sign_in(self, device):
        options = self.passkeys.begin_authentication(self.connection, None)
        return self.passkeys.complete_authentication(self.connection, options["challengeId"], device.response(options, False))

    def test_signup_claim_and_password_lifecycle(self):
        registered = self.signup()
        account = registered["accountId"]
        self.assertTrue(registered["username"].startswith("m_"))
        session = self.sign_in(self.device)
        self.assertEqual(account, session["accountId"])
        username = "member_" + uuid.uuid4().hex[:10]
        self.assertTrue(username_availability(self.connection, username)["available"])
        self.assertEqual(claim_account_username(self.connection, account, username)["accountId"], account)
        self.assertEqual(len(username_availability(self.connection, username)["suggestions"]), 3)
        self.assertEqual(self.connection.execute("SELECT username FROM mobster_user_profile WHERE account_id = %s",
                                                (account,)).fetchone()[0], username)
        token = session["accessToken"]
        with self.assertRaises(InvalidCredentials):
            self.passwords.change_password(self.connection, account, token, "a strong test password")
        self.passwords.confirm_session(self.connection, account, token, self.sign_in(self.device)["accessToken"])
        with self.assertRaises(PasskeyConflict):
            self.passkeys.revoke_credential(self.connection, account, token, b64(self.device.id))
        self.passwords.change_password(self.connection, account, token, "a strong test password")
        self.assertIsNone(self.passwords.authenticate_access_token(self.connection, token))
        with self.assertRaises(InvalidCredentials):
            self.passwords.rotate_refresh_token(self.connection, session["refreshToken"])
        password_session = self.passwords.create_username_session(self.connection, username, "a strong test password")
        self.assertEqual(password_session["accountId"], account)
        stored = self.connection.execute("SELECT password_hash FROM mobster_password_credential WHERE account_id = %s",
                                         (account,)).fetchone()[0]
        self.assertTrue(stored.startswith("$argon2id$"))

    def test_private_signup_is_atomic_for_both_credentials(self):
        from unittest.mock import patch
        from backend.mobster.auth_service import InvalidAuthInput
        from backend.tests.test_signup_privacy import FLAGS
        username = "private_" + uuid.uuid4().hex[:10]
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(InvalidAuthInput):
                self.passwords.create_password_account(
                    self.connection, username, "a strong test password", account_mode="private")
            self.assertFalse(self.connection.execute(
                "SELECT EXISTS(SELECT FROM fluxhub_account WHERE username=%s)", (username,)).fetchone()[0])
        role_name="signup_privacy_" + uuid.uuid4().hex
        role=sql.Identifier(role_name)
        schema_name=self.connection.execute("SELECT current_schema()").fetchone()[0]
        schema=sql.Identifier(schema_name)
        dsn=os.environ["MOBSTER_AUTH_TEST_DATABASE_URL"]
        from psycopg.conninfo import conninfo_to_dict
        opts=conninfo_to_dict(dsn); host=opts.get("host", "")
        assert opts.get("dbname", "").startswith("auth_") and host.startswith("/") and "," not in host and os.path.isdir(host)
        assert not opts.get("hostaddr") and not opts.get("service") and dsn not in (os.getenv("DATABASE_URL"),os.getenv("MOBSTER_DATABASE_URL"))
        self.connection.execute(sql.SQL("CREATE ROLE {} LOGIN NOBYPASSRLS NOSUPERUSER NOCREATEROLE").format(role))
        self.connection.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema,role))
        self.connection.execute(sql.SQL("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(schema,role))
        self.connection.execute(sql.SQL("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA {} TO {}").format(schema,role))
        self.connection.execute(sql.SQL("REVOKE INSERT,UPDATE,DELETE ON mobster_feature_activation,fluxhub_schema_migration FROM {}").format(role))
        self.connection.commit()
        try:
            with patch.dict(os.environ, FLAGS):
                with psycopg.connect(dsn,user=role_name,options="-c search_path="+schema_name) as runtime:
                    self.assertTrue(runtime.execute("SELECT row_security_active('content_item')").fetchone()[0])
                    with self.assertRaises(InvalidAuthInput):
                        self.passwords.create_password_account(runtime,username,"a strong test password",account_mode="private")
                self.connection.execute("UPDATE mobster_feature_activation SET enabled=true,change_ref='isolated signup test' WHERE feature='private_enrollment'")
                self.connection.commit()
                with psycopg.connect(dsn,user=role_name,options="-c search_path="+schema_name) as runtime:
                    password = self.passwords.create_password_account(runtime,username,"a strong test password",account_mode="private")
                    options = self.passkeys.begin_signup(runtime)
                    passkey = self.passkeys.complete_registration(runtime,None,None,options["challengeId"],
                        self.device.response(options, True),purpose="signup",account_mode="private")
                    for answer in (password, passkey):
                        self.assertEqual(answer["accountMode"], "private")
                        self.assertEqual(runtime.execute("SELECT account_mode FROM mobster_account_privacy WHERE account_id=%s",(answer["accountId"],)).fetchone()[0], "private")
                    runtime.rollback() # keep the fixture isolated from subsequent cases
        finally:
            self.connection.execute("UPDATE mobster_feature_activation SET enabled=false,change_ref='isolated rollback' WHERE feature='private_enrollment'")
            self.connection.execute(sql.SQL("DROP OWNED BY {}").format(role))
            self.connection.execute(sql.SQL("DROP ROLE {}").format(role))
            self.connection.commit()
        public = self.passwords.create_password_account(
            self.connection, "public_" + uuid.uuid4().hex[:10], "a strong test password")
        self.assertEqual(public["accountMode"], "public")
        self.assertIsNone(self.connection.execute(
            "SELECT account_mode FROM mobster_account_privacy WHERE account_id=%s",
            (public["accountId"],)).fetchone())

    def test_second_passkey_and_revocation(self):
        first = self.signup()
        account, token = first["accountId"], first["accessToken"]
        self.passwords.confirm_session(self.connection, account, token, self.sign_in(self.device)["accessToken"])
        other = TestAuthenticator()
        options = self.passkeys.begin_registration(self.connection, account, token)
        self.passkeys.complete_registration(self.connection, account, token, options["challengeId"], other.response(options, True))
        self.assertIsNone(self.passwords.authenticate_access_token(self.connection, token))
        current = self.sign_in(other)["accessToken"]
        self.passwords.confirm_session(self.connection, account, current, self.sign_in(other)["accessToken"])
        self.passkeys.revoke_credential(self.connection, account, current, b64(self.device.id))
        self.assertEqual(len(self.passkeys.list_credentials(self.connection, account)["passkeys"]), 1)
        self.assertEqual(self.sign_in(other)["accountId"], account)

    def test_verified_legacy_owner_keeps_uuid(self):
        uid = "legacy_" + uuid.uuid4().hex
        old = resolve_mobster_account_id(self.connection, uid)
        result = self.signup(old)
        self.assertEqual(result["accountId"], old)
        self.assertEqual(self.sign_in(self.device)["accountId"], old)
        with self.assertRaises(PasskeyConflict):
            self.passkeys.begin_signup(self.connection, old)

    def test_android_association_and_real_webauthn_roundtrip(self):
        # A signed Android origin is the SHA-256 of the app signing certificate,
        # not the APK file checksum. Register and authenticate using exactly
        # the same fingerprint that the RP exposes to Android.
        fingerprint = ":".join(("12",) * 32)
        env = {"MOBSTER_WEBAUTHN_RP_ID": TestAuthenticator.rp,
               "MOBSTER_WEBAUTHN_RP_NAME": "Mobster",
               "MOBSTER_ANDROID_ONLINE_CERT_SHA256": fingerprint}
        service = configured_passkey_service(env)
        self.assertEqual(assetlinks_payload(env)[0]["target"]["sha256_cert_fingerprints"], [fingerprint])
        self.assertEqual(assetlinks_payload(env)[0]["target"]["package_name"], "online.mobster")
        self.device = TestAuthenticator(android_origin(fingerprint))
        signup = service.begin_signup(self.connection)
        registered = service.complete_registration(
            self.connection, None, None, signup["challengeId"],
            self.device.response(signup, True), purpose="signup")
        options = service.begin_authentication(self.connection, None)
        signed_in = service.complete_authentication(
            self.connection, options["challengeId"], self.device.response(options, False))
        self.assertEqual(registered["accountId"], signed_in["accountId"])

        # Unknown APK signing identity must not be allowed even with valid
        # cryptographic proof from the otherwise enrolled key.
        unknown = android_origin(":".join(("34",) * 32))
        self.device.origin = unknown
        with self.assertRaises(InvalidPasskey):
            with self.connection.transaction():
                options = service.begin_authentication(self.connection, None)
                service.complete_authentication(
                    self.connection, options["challengeId"], self.device.response(options, False))
        with self.assertRaises(InvalidPasskey):
            with self.connection.transaction():
                options = service.begin_signup(self.connection)
                service.complete_registration(
                    self.connection, None, None, options["challengeId"],
                    self.device.response(options, True), purpose="signup")

    def test_password_account_can_add_android_passkey_and_sign_in(self):
        fingerprint = ":".join(("56",) * 32)
        service = configured_passkey_service({
            "MOBSTER_WEBAUTHN_RP_ID": TestAuthenticator.rp,
            "MOBSTER_WEBAUTHN_RP_NAME": "Mobster",
            "MOBSTER_ANDROID_ONLINE_CERT_SHA256": fingerprint,
        })
        username = "member_" + uuid.uuid4().hex[:10]
        password = "example test password 123"
        registered = self.passwords.create_password_account(self.connection, username, password)
        account, token = registered["accountId"], registered["accessToken"]
        proof = self.passwords.create_username_session(self.connection, username, password)
        self.passwords.confirm_session(self.connection, account, token, proof["accessToken"])
        device = TestAuthenticator(android_origin(fingerprint))
        options = service.begin_registration(self.connection, account, token)
        self.assertTrue(service.complete_registration(
            self.connection, account, token, options["challengeId"], device.response(options, True)
        )["registered"])
        options = service.begin_authentication(self.connection, username)
        result = service.complete_authentication(
            self.connection, options["challengeId"], device.response(options, False))
        self.assertEqual(result["accountId"], account)
        self.assertEqual(len(service.list_credentials(self.connection, account)["passkeys"]), 1)
