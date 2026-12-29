"""One-time email possession for signup; independent of optional recovery email.

Email identities and codes are HMAC-derived; raw addresses/codes are never
persisted in Mobster, and app-owned sending is explicitly configured.
"""
from __future__ import annotations

import hmac
from html import escape
import json
import re
import secrets
import uuid

from .phone_signup import SignupProofRequired, SignupRateLimited, request_uuid, ticket_digest
from .recovery_service import RecoveryEmailService


class EmailUnavailable(Exception):
    pass


class EmailSignupConflict(Exception):
    pass


def normalize_email(value):
    return RecoveryEmailService.normalize_email(value)


def canonical_email_identity(email):
    # Prevent trivial case/known Gmail alias variants from creating new accounts.
    # Other providers may offer aliases; verification is not proof of personhood.
    local, domain = normalize_email(email).lower().rsplit("@", 1)
    if domain in {"gmail.com", "googlemail.com"}:
        local = local.split("+", 1)[0].replace(".", "")
        domain = "gmail.com"
    if not local:
        raise ValueError("email is invalid")
    return local + "@" + domain


def _verified_sender(value):
    sender = normalize_email(value)
    domain = sender.rsplit("@", 1)[1]
    if domain != "mobster.online" and not domain.endswith(".mobster.online"):
        raise ValueError("configure an app-owned verified sending domain")
    return sender


SIGNUP_EMAIL_SUBJECT = "Your Mobster verification code"


def _signup_email_html(message):
    """Render the same plain-text email with an intact, selectable OTP.

    Gmail controls its own Copy code shortcut; no script, hidden metadata,
    external images, or code in a URL are needed. Escape all message text.
    """
    blocks = []
    for block in message.split("\n\n"):
        if re.fullmatch(r"[0-9]{6}", block):
            # Keep the six digits in one real text node, including leading zeros.
            blocks.append(
                '<p style="font-size:32px;line-height:1.4;font-weight:700;'
                'font-family:Arial,sans-serif;margin:16px 0;color:#0c0f14;'
                'background:#f1f2f6;padding:20px;text-align:center;'
                'border-radius:12px;">' + escape(block) + '</p>'
            )
        else:
            blocks.append('<p style="margin:12px 0;line-height:1.6;">'
                          + escape(block).replace("\n", "<br>") + '</p>')
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '</head><body style="margin:0;background:#f1f2f6;color:#1e1e1e;'
        'font:16px Arial,sans-serif;">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0">'
        '<tr><td align="center" style="padding:24px 12px;">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
        'style="max-width:520px;background:#ffffff;border-radius:16px;">'
        '<tr><td style="padding:28px;">'
        '<p style="font-size:22px;font-weight:700;margin:0 0 24px;">Mobster</p>'
        '<h1 style="font-size:24px;line-height:1.3;margin:0 0 20px;">Verify your email</h1>'
        + "".join(blocks) +
        '</td></tr></table></td></tr></table></body></html>'
    )


def _send_transactional_email(url, payload, headers, receipt_field, accepted_statuses):
    import requests
    try:
        with requests.post(url, json=payload, headers=headers,
                           allow_redirects=False, timeout=(3, 10), stream=True) as response:
            if response.status_code not in accepted_statuses:
                raise EmailUnavailable("email verification unavailable")
            body = bytearray()
            for chunk in response.iter_content(chunk_size=256):
                body.extend(chunk)
                if len(body) > 1024:
                    raise EmailUnavailable("email verification unavailable")
            result = json.loads(body.decode("utf-8"))
            if (not isinstance(result, dict) or
                    not isinstance(result.get(receipt_field), str) or
                    not result[receipt_field].strip()):
                raise EmailUnavailable("email verification unavailable")
    except Exception:
        # No provider details, addresses, OTPs, request URLs or credentials.
        # No fallback/retry: the provider might have accepted an ambiguous send.
        raise EmailUnavailable("email verification unavailable") from None


class ResendEmailGateway:
    """HTTPS-only transactional sending; no sign-up or account provisioning."""
    max_daily_limit = 90

    def __init__(self, key, sender):
        if not isinstance(key, str) or not re.fullmatch(r"re_[A-Za-z0-9_-]{12,256}", key):
            raise ValueError("configure an email sending-only API credential")
        self.key, self.sender = key, _verified_sender(sender)

    def send(self, email, message):
        _send_transactional_email(
            "https://api.resend.com/emails",
            {"from": self.sender, "to": [email],
             "subject": SIGNUP_EMAIL_SUBJECT, "text": message,
             "html": _signup_email_html(message)},
            {"Authorization": "Bearer " + self.key}, "id", range(200, 300),
        )


class BrevoEmailGateway:
    """Temporary free-tier HTTPS sender; Mobster still generates and verifies OTPs."""

    # Leave headroom below the published 300/day shared account limit.
    max_daily_limit = 270

    def __init__(self, key, sender):
        # Validate the transport credential without embedding it or relying on
        # a single provider-specific future key prefix.
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,512}", key):
            raise ValueError("configure a Brevo API credential")
        self.key, self.sender = key, _verified_sender(sender)

    def send(self, email, message):
        _send_transactional_email(
            "https://api.brevo.com/v3/smtp/email",
            {"sender": {"name": "Mobster", "email": self.sender},
             "to": [{"email": email}], "subject": SIGNUP_EMAIL_SUBJECT,
             "textContent": message, "htmlContent": _signup_email_html(message)},
            {"api-key": self.key, "accept": "application/json"}, "messageId", (201,),
        )


class EmailSignupService:
    challenge_ticket_column = "email_signup_ticket_id"

    def __init__(self, secret, email_gateway, daily_limit):
        if not isinstance(secret, bytes) or len(secret) < 32:
            raise ValueError("configure a stable separate signup secret (at least 32 bytes)")
        if not callable(getattr(email_gateway, "send", None)):
            raise ValueError("configure real email delivery")
        max_daily_limit = getattr(email_gateway, "max_daily_limit", 90)
        if type(daily_limit) is not int or not 1 <= daily_limit <= max_daily_limit:
            raise ValueError("configure a daily email budget within the selected provider allowance")
        self.secret = secret
        self.gateway = email_gateway
        self.daily_limit = daily_limit

    def _digest(self, context, *values):
        return hmac.digest(self.secret, (context + "\0" + "\0".join(map(str, values))).encode("ascii"), "sha256")

    def reserve(self, connection, email, request_id):
        email = normalize_email(email)
        request_id = request_uuid(request_id)
        identity = self._digest("email-v1", canonical_email_identity(email))
        otp = f"{secrets.randbelow(1_000_000):06d}"
        otp_hash = self._digest("email-otp-v1", request_id, otp)
        # Serialize global send budget and per-email cooldown, including failures.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext('mobster-email-send-budget-v1')::bigint)")
            cursor.execute("""SELECT count(*) FROM mobster_email_signup_challenge
                WHERE created_at > now() - interval '24 hours'""")
            if cursor.fetchone()[0] >= self.daily_limit:
                raise SignupRateLimited("Email delivery limit reached; try again later")
            cursor.execute("""SELECT count(*), coalesce(bool_or(created_at > now() - interval '60 seconds'),false)
                FROM mobster_email_signup_challenge
                WHERE email_hmac = %s AND created_at > now() - interval '24 hours'""", (identity,))
            count, cooldown = cursor.fetchone()
            if cooldown or count >= 3:
                raise SignupRateLimited("Email delivery limit reached; try again later")
            cursor.execute("""UPDATE mobster_email_signup_challenge SET invalidated_at = now()
                WHERE email_hmac = %s AND verified_at IS NULL AND invalidated_at IS NULL""", (identity,))
            cursor.execute("""INSERT INTO mobster_email_signup_challenge
                (request_id, email_hmac, otp_hmac) VALUES (%s,%s,%s)
                ON CONFLICT (request_id) DO NOTHING RETURNING request_id""",
                (request_id, identity, otp_hash))
            if not cursor.fetchone():
                raise SignupRateLimited("start a new verification request")
            # Bound temporary PII-derived records; preserve the verified account binding.
            cursor.execute("""DELETE FROM mobster_email_signup_challenge
                WHERE created_at < now() - interval '2 days'""")
        message = (f"Your Mobster verification code is:\n\n{otp}\n\n"
                   "This code expires in 5 minutes.\n\n"
                   "If you did not request this code, ignore this email. Never share your code.")
        # Returned ONLY to server route, never serialized to a client.
        return email, message, request_id

    def send_reserved(self, connection, prepared):
        email, message, request_id = prepared
        try:
            self.gateway.send(email, message)
        except Exception:
            with connection.cursor() as cursor:
                cursor.execute("""UPDATE mobster_email_signup_challenge SET invalidated_at = now()
                    WHERE request_id = %s""", (request_id,))
            raise EmailUnavailable("Email verification is unavailable") from None
        with connection.cursor() as cursor:
            cursor.execute("""UPDATE mobster_email_signup_challenge SET sent_at = now()
                WHERE request_id = %s AND invalidated_at IS NULL AND expires_at > now()
                RETURNING request_id""", (request_id,))
            if not cursor.fetchone():
                raise EmailUnavailable("start a new verification request")

    def verify(self, connection, request_id, otp):
        request_id = request_uuid(request_id)
        if not isinstance(otp, str) or not re.fullmatch(r"[0-9]{6}", otp):
            raise ValueError("enter the six-digit email code")
        with connection.cursor() as cursor:
            cursor.execute("""SELECT email_hmac, otp_hmac FROM mobster_email_signup_challenge
                WHERE request_id = %s AND expires_at > now() AND sent_at IS NOT NULL
                AND invalidated_at IS NULL AND verified_at IS NULL AND attempts < 5
                FOR UPDATE""", (request_id,))
            row = cursor.fetchone()
            if not row:
                return None
            identity, expected = row
            valid = hmac.compare_digest(bytes(expected), self._digest("email-otp-v1", request_id, otp))
            cursor.execute("""UPDATE mobster_email_signup_challenge SET attempts = attempts + 1
                WHERE request_id = %s""", (request_id,))
            if not valid:
                # The route commits even on bad OTP to preserve attempt limit.
                return None
            token = secrets.token_urlsafe(32)
            cursor.execute("""UPDATE mobster_email_signup_challenge SET verified_at = now()
                WHERE request_id = %s""", (request_id,))
            cursor.execute("""INSERT INTO mobster_email_signup_ticket
                (ticket_id, token_sha256, email_hmac, request_id) VALUES (%s,%s,%s,%s)""",
                (uuid.uuid4(), ticket_digest(token), identity, request_id))
            return token

    @staticmethod
    def require_ticket(cursor, token):
        cursor.execute("""SELECT ticket_id, email_hmac FROM mobster_email_signup_ticket
            WHERE token_sha256 = %s AND expires_at > now() AND consumed_at IS NULL FOR UPDATE""",
            (ticket_digest(token),))
        row = cursor.fetchone()
        if not row:
            raise SignupProofRequired("verify your email first")
        return row

    @classmethod
    def bind_account(cls, cursor, account_id, token, bound_ticket_id=None):
        ticket_id, email_hash = cls.require_ticket(cursor, token)
        if bound_ticket_id is not None and str(bound_ticket_id) != str(ticket_id):
            raise SignupProofRequired("verify your email first")
        # The unique email HMAC is the final guard, including racing requests
        # with separately verified tickets. No orphan account on conflict.
        cursor.execute("""INSERT INTO mobster_verified_account_email (account_id, email_hmac)
            VALUES (%s,%s) ON CONFLICT (email_hmac) DO NOTHING RETURNING account_id""",
            (account_id, email_hash))
        if not cursor.fetchone():
            raise EmailSignupConflict("could not create account; use your existing sign-in or contact support")
        cursor.execute("""UPDATE mobster_email_signup_ticket SET consumed_at = now()
            WHERE ticket_id = %s""", (ticket_id,))


def configured_email_signup(environ):
    # Explicit rollout only; absent/invalid transport never issues proof.
    if environ.get("MOBSTER_REQUIRE_EMAIL_SIGNUP", "false").strip().lower() != "true":
        return None
    try:
        secret = bytes.fromhex(environ.get("MOBSTER_EMAIL_SIGNUP_SECRET_HEX", ""))
        sender = environ.get("MOBSTER_SIGNUP_EMAIL_FROM", "")
        provider = environ.get("MOBSTER_EMAIL_SIGNUP_PROVIDER", "resend").strip().lower()
        if provider == "resend":
            gateway = ResendEmailGateway(environ.get("MOBSTER_SIGNUP_RESEND_KEY", ""), sender)
        elif provider == "brevo":
            gateway = BrevoEmailGateway(environ.get("MOBSTER_SIGNUP_BREVO_KEY", ""), sender)
        else:
            return None
        return EmailSignupService(secret, gateway, int(environ.get("MOBSTER_EMAIL_DAILY_LIMIT", "0")))
    except (ValueError, TypeError):
        return None
