import unittest
import uuid
from unittest.mock import patch

from mobster.email_signup import (
    EmailSignupService, EmailSignupConflict, SignupProofRequired,
    SignupRateLimited, EmailUnavailable, configured_email_signup, ticket_digest,
    canonical_email_identity, ResendEmailGateway,
)


class Cursor:
    def __init__(self, rows):
        self.rows = iter(rows)
        self.operations = []
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def execute(self, sql, params=()):
        self.operations.append((" ".join(sql.split()), params))
    def fetchone(self): return next(self.rows)


class Connection:
    def __init__(self, rows):
        self.cur = Cursor(rows)
    def cursor(self): return self.cur


class Gateway:
    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail
    def send(self, number, message):
        if self.fail:
            raise RuntimeError("private provider detail")
        self.sent.append((number, message))


class EmailSignupTests(unittest.TestCase):
    def setUp(self):
        self.gateway = Gateway()
        self.service = EmailSignupService(b"a" * 32, self.gateway, 90)
        self.req = str(uuid.uuid4())
        self.email = "Example.User+signup@gmail.com"

    def test_reserve_never_persists_plain_email_or_otp_and_send(self):
        conn = Connection([(0,), (0, False), (self.req,)])
        with patch("mobster.email_signup.secrets.randbelow", return_value=42):
            prepared = self.service.reserve(conn, self.email, self.req)
        self.assertIn("000042", prepared[1])
        self.assertIn("expires in 5 minutes", prepared[1])
        ops = repr(conn.cur.operations)
        self.assertNotIn(self.email, ops)
        self.assertNotIn("000042", ops)
        self.service.send_reserved(Connection([(self.req,)]), prepared)
        self.assertEqual(self.gateway.sent, [(self.email, prepared[1])])

    def test_rate_limited_before_send(self):
        for rows in [[(90,)], [(0,), (1,True)], [(0,), (3,False)]]:
            with self.assertRaises(SignupRateLimited):
                self.service.reserve(Connection(rows), self.email, self.req)
        self.assertEqual(self.gateway.sent, [])

    def test_wrong_otp_increments_attempt_and_no_ticket(self):
        digest = self.service._digest("email-otp-v1", uuid.UUID(self.req), "123456")
        conn = Connection([(b"b"*32, digest)])
        self.assertIsNone(self.service.verify(conn, self.req, "654321"))
        self.assertIn("attempts = attempts + 1", repr(conn.cur.operations))
        self.assertNotIn("INSERT INTO mobster_email_signup_ticket", repr(conn.cur.operations))
        self.assertIsNone(self.service.verify(Connection([None]), self.req, "123456"))

    def test_correct_otp_produces_opaque_ticket_and_stores_digest(self):
        digest = self.service._digest("email-otp-v1", uuid.UUID(self.req), "123456")
        conn = Connection([(b"b"*32, digest)])
        token = self.service.verify(conn, self.req, "123456")
        self.assertEqual(len(token), 43)
        self.assertNotIn(token, repr(conn.cur.operations))
        self.assertIn(ticket_digest(token), conn.cur.operations[-1][1])

    def test_bind_conflict_or_mismatched_ticket_fails_without_consuming(self):
        token = "a"*43
        ticket = uuid.uuid4()
        for rows, bound, error in [
            ([(ticket,b"b"*32),None], ticket, EmailSignupConflict),
            ([(ticket,b"b"*32)], uuid.uuid4(), SignupProofRequired),
            ([None], None, SignupProofRequired),
        ]:
            cur = Cursor(rows)
            with self.assertRaises(error):
                self.service.bind_account(cur, uuid.uuid4(), token, bound)
            self.assertNotIn("consumed_at = now()", repr(cur.operations))
        cur = Cursor([(ticket,b"b"*32), (uuid.uuid4(),)])
        self.service.bind_account(cur, uuid.uuid4(), token, ticket)
        self.assertIn("consumed_at = now()", repr(cur.operations))

    def test_failed_delivery_invalidates(self):
        self.service.gateway = Gateway(fail=True)
        conn = Connection([])
        with self.assertRaises(EmailUnavailable) as failed:
            self.service.send_reserved(conn, (self.email, "message", self.req))
        self.assertIn("invalidated_at", repr(conn.cur.operations))
        self.assertNotIn("private provider detail", str(failed.exception))

    def test_no_delivery_not_configured(self):
        self.assertIsNone(configured_email_signup({"MOBSTER_REQUIRE_EMAIL_SIGNUP": "true"}))
        self.assertIsNone(configured_email_signup({}))


    def test_identity_aliases_and_sender_domain(self):
        self.assertEqual(canonical_email_identity("A.B+tag@googlemail.com"), "ab@gmail.com")
        self.assertEqual(canonical_email_identity("AB@gmail.com"), "ab@gmail.com")
        self.assertEqual(canonical_email_identity("Name+tag@example.org"), "name+tag@example.org")
        with self.assertRaises(ValueError):
            ResendEmailGateway("re_" + "A" * 20, "someone@gmail.com")
        with self.assertRaises(ValueError):
            canonical_email_identity("not-a-valid-email")
        with self.assertRaises(ValueError):
            EmailSignupService(b"a" * 32, self.gateway, 91)

    def test_configuration_requires_explicit_gate_and_stable_secret(self):
        env = {"MOBSTER_REQUIRE_EMAIL_SIGNUP":"true",
               "MOBSTER_SIGNUP_RESEND_KEY":"re_" + "a" * 30,
               "MOBSTER_SIGNUP_EMAIL_FROM":"verify@auth.mobster.online",
               "MOBSTER_EMAIL_SIGNUP_SECRET_HEX":"a" * 64,
               "MOBSTER_EMAIL_DAILY_LIMIT":"90"}
        self.assertIsInstance(configured_email_signup(env), EmailSignupService)
        env["MOBSTER_REQUIRE_EMAIL_SIGNUP"] = "false"
        self.assertIsNone(configured_email_signup(env))
        env["MOBSTER_REQUIRE_EMAIL_SIGNUP"] = "true"
        del env["MOBSTER_EMAIL_SIGNUP_SECRET_HEX"]
        self.assertIsNone(configured_email_signup(env))

    def test_passkey_ticket_columns_are_independent(self):
        from mobster.passkey_service import PasskeyAuthService
        from mobster.phone_signup import PhoneSignupService
        self.assertEqual(PasskeyAuthService._signup_ticket_column(self.service), "email_signup_ticket_id")
        phone = PhoneSignupService(b"a"*32, self.gateway, "abcdefghijk", 100)
        self.assertEqual(PasskeyAuthService._signup_ticket_column(phone), "signup_ticket_id")

    def test_gateway_acceptance_and_rejection_are_bounded_and_private(self):
        from unittest.mock import MagicMock
        gateway = ResendEmailGateway("re_" + "A"*20, "verify@mobster.online")
        response = MagicMock()
        response.__enter__.return_value = response
        response.status_code = 200
        response.iter_content.return_value = [b'{"id":"fixture"}']
        with patch("requests.post", return_value=response) as post:
            gateway.send("private@example.org", "Code 123456")
            self.assertEqual(post.call_args.args[0], "https://api.resend.com/emails")
            self.assertFalse(post.call_args.kwargs["allow_redirects"])
            self.assertEqual(post.call_args.kwargs["json"]["to"], ["private@example.org"])
            response.iter_content.return_value = [b"x"*1025]
            with self.assertRaises(EmailUnavailable) as failure:
                gateway.send("private@example.org", "Code 123456")
            self.assertNotIn("private@example.org", str(failure.exception))
            self.assertNotIn("123456", str(failure.exception))
            response.status_code = 429
            response.iter_content.return_value = [b'{"id":"fixture"}']
            with self.assertRaises(EmailUnavailable):
                gateway.send("private@example.org", "Code 123456")
