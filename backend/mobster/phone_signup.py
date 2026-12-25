"""One-time proof of possession for Mobster signup; no Firebase authentication.

The transport is injected, sends a server-generated SMS, and must be explicitly
configured. Neither a client assertion nor an unavailable gateway can issue proof.
Only HMACs of numbers and OTPs, and hashes of opaque tickets, are persisted.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import uuid
from urllib.parse import urlsplit


class SignupProofRequired(Exception):
    pass


class SignupRateLimited(Exception):
    pass


class SmsUnavailable(Exception):
    pass


class PhoneSignupConflict(Exception):
    pass


def normalize_phone(value):
    if not isinstance(value, str) or not re.fullmatch(r"\+[1-9][0-9]{7,14}", value):
        raise ValueError("enter your mobile number with country code, e.g. +919876543210")
    return value


def request_uuid(value):
    try:
        parsed = uuid.UUID(str(value))
        if parsed.version != 4 or str(parsed) != value:
            raise ValueError()
        return parsed
    except (TypeError, AttributeError, ValueError):
        raise ValueError("invalid verification request") from None


def ticket_digest(token):
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise SignupProofRequired("verify your mobile number first")
    return hashlib.sha256(token.encode("ascii")).digest()


def normalize_signup_username(value):
    from .auth_service import PasswordAuthService, InvalidAuthInput
    username = PasswordAuthService.normalize_username(value)
    if username.startswith("m_"):
        raise InvalidAuthInput("this username prefix is reserved")
    return username


class HttpsSmsGateway:
    """Explicitly configured HTTPS JSON adapter for a trusted delivery service.

    Operator must provision a compliant SMS service implementing this contract:
    POST {to,message} (Bearer token), direct success JSON {"accepted":true}.
    No automatic retries; no gateway responses/credentials are logged.
    """
    def __init__(self, url, token):
        try:
            parsed = urlsplit(url)
            if (parsed.scheme != "https" or not parsed.hostname or
                    parsed.username is not None or parsed.password is not None or
                    parsed.fragment or parsed.query or len(url) > 2048):
                raise ValueError()
        except (TypeError, ValueError):
            raise ValueError("configure a trusted HTTPS SMS gateway") from None
        if not isinstance(token, str) or len(token) < 24 or any(c.isspace() for c in token):
            raise ValueError("configure an SMS gateway credential")
        self.url, self.token = url, token

    def send(self, number, message):
        import requests
        try:
            with requests.post(self.url, json={"to": number, "message": message},
                               headers={"Authorization": "Bearer " + self.token},
                               allow_redirects=False, timeout=(3, 10), stream=True) as response:
                if not 200 <= response.status_code < 300:
                    raise SmsUnavailable("SMS verification is unavailable")
                body = bytearray()
                for chunk in response.iter_content(chunk_size=256):
                    body.extend(chunk)
                    if len(body) > 1024:
                        raise SmsUnavailable("SMS verification is unavailable")
                result = json.loads(body.decode("utf-8"))
                if not isinstance(result, dict) or result.get("accepted") is not True:
                    raise SmsUnavailable("SMS verification is unavailable")
        except Exception:
            # Gateway exceptions can include response bodies or request URLs.
            raise SmsUnavailable("SMS verification is unavailable") from None


class PhoneSignupService:
    def __init__(self, secret, sms_gateway, app_hash, daily_limit):
        if not isinstance(secret, bytes) or len(secret) < 32:
            raise ValueError("configure a stable separate signup secret (at least 32 bytes)")
        if not callable(getattr(sms_gateway, "send", None)):
            raise ValueError("configure real SMS delivery")
        if not isinstance(app_hash, str) or not re.fullmatch(r"[A-Za-z0-9+/]{11}", app_hash):
            raise ValueError("configure the signed APK SMS Retriever hash")
        if type(daily_limit) is not int or not 1 <= daily_limit <= 100_000:
            raise ValueError("configure an explicit daily SMS budget limit")
        self.secret = secret
        self.gateway = sms_gateway
        self.app_hash = app_hash
        self.daily_limit = daily_limit

    def _digest(self, context, *values):
        return hmac.digest(self.secret, (context + "\0" + "\0".join(map(str, values))).encode("ascii"), "sha256")

    def reserve(self, connection, number, request_id):
        number = normalize_phone(number)
        request_id = request_uuid(request_id)
        identity = self._digest("mobile-v1", number)
        otp = f"{secrets.randbelow(1_000_000):06d}"
        otp_hash = self._digest("otp-v1", request_id, otp)
        # Serialize global send budget and per-number cooldown, including failures.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext('mobster-sms-send-budget-v1')::bigint)")
            cursor.execute("""SELECT count(*) FROM mobster_phone_signup_challenge
                WHERE created_at > now() - interval '24 hours'""")
            if cursor.fetchone()[0] >= self.daily_limit:
                raise SignupRateLimited("SMS delivery limit reached; try again later")
            cursor.execute("""SELECT count(*), coalesce(bool_or(created_at > now() - interval '60 seconds'),false)
                FROM mobster_phone_signup_challenge
                WHERE phone_hmac = %s AND created_at > now() - interval '24 hours'""", (identity,))
            count, cooldown = cursor.fetchone()
            if cooldown or count >= 3:
                raise SignupRateLimited("SMS delivery limit reached; try again later")
            cursor.execute("""UPDATE mobster_phone_signup_challenge SET invalidated_at = now()
                WHERE phone_hmac = %s AND verified_at IS NULL AND invalidated_at IS NULL""", (identity,))
            cursor.execute("""INSERT INTO mobster_phone_signup_challenge
                (request_id, phone_hmac, otp_hmac) VALUES (%s,%s,%s)
                ON CONFLICT (request_id) DO NOTHING RETURNING request_id""",
                (request_id, identity, otp_hash))
            if not cursor.fetchone():
                raise SignupRateLimited("start a new verification request")
            # Bound temporary PII-derived records; preserve the verified account binding.
            cursor.execute("""DELETE FROM mobster_phone_signup_challenge
                WHERE created_at < now() - interval '2 days'""")
        reference = request_id.hex[:12]
        message = f"Mobster code: {otp}\nRef: {reference}\n{self.app_hash}"
        assert len(message.encode("ascii")) <= 140
        # Returned ONLY to server route, never serialized to a client.
        return number, message, request_id

    def send_reserved(self, connection, prepared):
        number, message, request_id = prepared
        try:
            self.gateway.send(number, message)
        except Exception:
            with connection.cursor() as cursor:
                cursor.execute("""UPDATE mobster_phone_signup_challenge SET invalidated_at = now()
                    WHERE request_id = %s""", (request_id,))
            raise SmsUnavailable("SMS verification is unavailable") from None
        with connection.cursor() as cursor:
            cursor.execute("""UPDATE mobster_phone_signup_challenge SET sent_at = now()
                WHERE request_id = %s AND invalidated_at IS NULL AND expires_at > now()
                RETURNING request_id""", (request_id,))
            if not cursor.fetchone():
                raise SmsUnavailable("start a new verification request")

    def verify(self, connection, request_id, otp):
        request_id = request_uuid(request_id)
        if not isinstance(otp, str) or not re.fullmatch(r"[0-9]{6}", otp):
            raise ValueError("enter the six-digit SMS code")
        with connection.cursor() as cursor:
            cursor.execute("""SELECT phone_hmac, otp_hmac FROM mobster_phone_signup_challenge
                WHERE request_id = %s AND expires_at > now() AND sent_at IS NOT NULL
                AND invalidated_at IS NULL AND verified_at IS NULL AND attempts < 5
                FOR UPDATE""", (request_id,))
            row = cursor.fetchone()
            if not row:
                return None
            identity, expected = row
            valid = hmac.compare_digest(bytes(expected), self._digest("otp-v1", request_id, otp))
            cursor.execute("""UPDATE mobster_phone_signup_challenge SET attempts = attempts + 1
                WHERE request_id = %s""", (request_id,))
            if not valid:
                # The route commits even on bad OTP to preserve attempt limit.
                return None
            token = secrets.token_urlsafe(32)
            cursor.execute("""UPDATE mobster_phone_signup_challenge SET verified_at = now()
                WHERE request_id = %s""", (request_id,))
            cursor.execute("""INSERT INTO mobster_phone_signup_ticket
                (ticket_id, token_sha256, phone_hmac, request_id) VALUES (%s,%s,%s,%s)""",
                (uuid.uuid4(), ticket_digest(token), identity, request_id))
            return token

    @staticmethod
    def require_ticket(cursor, token):
        cursor.execute("""SELECT ticket_id, phone_hmac FROM mobster_phone_signup_ticket
            WHERE token_sha256 = %s AND expires_at > now() AND consumed_at IS NULL FOR UPDATE""",
            (ticket_digest(token),))
        row = cursor.fetchone()
        if not row:
            raise SignupProofRequired("verify your mobile number first")
        return row

    @classmethod
    def bind_account(cls, cursor, account_id, token, bound_ticket_id=None):
        ticket_id, phone_hash = cls.require_ticket(cursor, token)
        if bound_ticket_id is not None and str(bound_ticket_id) != str(ticket_id):
            raise SignupProofRequired("verify your mobile number first")
        # The unique phone HMAC is the final guard, including racing requests
        # with separately verified tickets. No orphan account on conflict.
        cursor.execute("""INSERT INTO mobster_verified_account_phone (account_id, phone_hmac)
            VALUES (%s,%s) ON CONFLICT (phone_hmac) DO NOTHING RETURNING account_id""",
            (account_id, phone_hash))
        if not cursor.fetchone():
            raise PhoneSignupConflict("could not create account; use your existing sign-in or contact support")
        cursor.execute("""UPDATE mobster_phone_signup_ticket SET consumed_at = now()
            WHERE ticket_id = %s""", (ticket_id,))


def configured_phone_signup(environ):
    """No paid transport/provider is activated by the source change."""
    if environ.get("MOBSTER_REQUIRE_PHONE_SIGNUP", "false").strip().lower() != "true":
        return None
    try:
        secret = bytes.fromhex(environ.get("MOBSTER_SIGNUP_SECRET_HEX", ""))
        daily_limit = int(environ.get("MOBSTER_SMS_DAILY_LIMIT", "0"))
        return PhoneSignupService(secret, HttpsSmsGateway(
            environ.get("MOBSTER_SMS_GATEWAY_URL", ""),
            environ.get("MOBSTER_SMS_GATEWAY_TOKEN", "")),
            environ.get("MOBSTER_SMS_APP_HASH", ""), daily_limit)
    except (ValueError, TypeError):
        # Gate stays enabled, but signup routes fail closed. Never break login.
        return None
