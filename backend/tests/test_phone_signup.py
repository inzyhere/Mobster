import unittest
import uuid
from unittest.mock import patch

from mobster.phone_signup import (
    PhoneSignupService, PhoneSignupConflict, SignupProofRequired,
    SignupRateLimited, SmsUnavailable, configured_phone_signup, ticket_digest,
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


class PhoneSignupTests(unittest.TestCase):
    def setUp(self):
        self.gateway = Gateway()
        self.service = PhoneSignupService(b"a" * 32, self.gateway, "abcdefghijk", 100)
        self.req = str(uuid.uuid4())
        self.number = "+919876543210"

    def test_reserve_never_persists_plain_phone_or_otp_and_send(self):
        conn = Connection([(0,), (0, False), (self.req,)])
        with patch("mobster.phone_signup.secrets.randbelow", return_value=42):
            prepared = self.service.reserve(conn, self.number, self.req)
        self.assertIn("000042", prepared[1])
        self.assertEqual(prepared[1], "Mobster code: 000042\nRef: " + self.req.replace("-", "")[:12] + "\nabcdefghijk")
        self.assertLessEqual(len(prepared[1].encode()), 140)
        ops = repr(conn.cur.operations)
        self.assertNotIn(self.number, ops)
        self.assertNotIn("000042", ops)
        self.service.send_reserved(Connection([(self.req,)]), prepared)
        self.assertEqual(self.gateway.sent, [(self.number, prepared[1])])

    def test_rate_limited_before_send(self):
        for rows in [[(100,)], [(0,), (1,True)], [(0,), (3,False)]]:
            with self.assertRaises(SignupRateLimited):
                self.service.reserve(Connection(rows), self.number, self.req)
        self.assertEqual(self.gateway.sent, [])

    def test_wrong_otp_increments_attempt_and_no_ticket(self):
        digest = self.service._digest("otp-v1", uuid.UUID(self.req), "123456")
        conn = Connection([(b"b"*32, digest)])
        self.assertIsNone(self.service.verify(conn, self.req, "654321"))
        self.assertIn("attempts = attempts + 1", repr(conn.cur.operations))
        self.assertNotIn("INSERT INTO mobster_phone_signup_ticket", repr(conn.cur.operations))
        self.assertIsNone(self.service.verify(Connection([None]), self.req, "123456"))

    def test_correct_otp_produces_opaque_ticket_and_stores_digest(self):
        digest = self.service._digest("otp-v1", uuid.UUID(self.req), "123456")
        conn = Connection([(b"b"*32, digest)])
        token = self.service.verify(conn, self.req, "123456")
        self.assertEqual(len(token), 43)
        self.assertNotIn(token, repr(conn.cur.operations))
        self.assertIn(ticket_digest(token), conn.cur.operations[-1][1])

    def test_bind_conflict_or_mismatched_ticket_fails_without_consuming(self):
        token = "a"*43
        ticket = uuid.uuid4()
        for rows, bound, error in [
            ([(ticket,b"b"*32),None], ticket, PhoneSignupConflict),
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
        with self.assertRaises(SmsUnavailable) as failed:
            self.service.send_reserved(conn, (self.number, "message", self.req))
        self.assertIn("invalidated_at", repr(conn.cur.operations))
        self.assertNotIn("private provider detail", str(failed.exception))

    def test_no_delivery_not_configured(self):
        self.assertIsNone(configured_phone_signup({"MOBSTER_REQUIRE_PHONE_SIGNUP": "true"}))
        self.assertIsNone(configured_phone_signup({}))

class PhotoDraftTests(unittest.TestCase):
    def test_sanitizes_to_bounded_metadata_free_jpeg(self):
        import base64
        from io import BytesIO
        from PIL import Image
        from mobster.profile_photo_draft import sanitize_photo, MAX_OUTPUT
        image = Image.new("RGB", (320, 256), (200, 50, 100))
        exif = image.getexif()
        exif[270] = "private metadata"
        original = BytesIO()
        image.save(original, format="JPEG", exif=exif)
        result = sanitize_photo(base64.b64encode(original.getvalue()).decode())
        self.assertLessEqual(len(result), MAX_OUTPUT)
        with Image.open(BytesIO(result)) as decoded:
            self.assertEqual(decoded.size, (256,256))
            self.assertFalse(decoded.getexif())

    def test_owner_scope_and_reject_unverified_upload(self):
        from mobster.profile_photo_draft import handle_photo_draft
        owner = uuid.uuid4()
        conn = Connection([None])
        self.assertEqual(handle_photo_draft(conn, owner, {"action":"get"}), {"status":"none"})
        self.assertEqual(conn.cur.operations[-1][1], (owner,))
        with self.assertRaises(ValueError):
            handle_photo_draft(Connection([]), owner, {"action":"get", "accountId":str(uuid.uuid4())})
        with self.assertRaises(PermissionError):
            handle_photo_draft(Connection([None]), owner, {"action":"upload", "jpeg":"invalid"})
