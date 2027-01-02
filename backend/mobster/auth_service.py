"""Password fallback and opaque session primitives for Mobster.

All methods accept a DB-API connection and leave transaction ownership to the caller.
The host must enforce TLS, request rate limits, body limits and abuse controls.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import uuid

from argon2 import PasswordHasher
from argon2.exceptions import (
    HashingError,
    InvalidHashError,
    VerificationError,
    VerifyMismatchError,
)

_USERNAME = re.compile(r"^[a-z0-9_]{3,32}$")
_ACCESS_MINUTES = 15
_REFRESH_DAYS = 30
_TOKEN_BYTES = 48


class AuthError(Exception):
    pass


class InvalidCredentials(AuthError):
    pass


class UsernameUnavailable(AuthError):
    pass


class InvalidAuthInput(AuthError):
    pass


class RefreshReplayDetected(AuthError):
    pass


class PasswordAuthService:
    """Server-side username/password fallback and revocable opaque sessions."""

    def __init__(self, password_hasher=None):
        self.password_hasher = password_hasher or PasswordHasher(
            time_cost=3, memory_cost=65536, parallelism=4,
            hash_len=32, salt_len=16,
        )
        # A fixed dummy hash keeps unknown usernames on the expensive verify path.
        self._dummy_hash = self.password_hasher.hash(
            secrets.token_urlsafe(32)
        )

    @staticmethod
    def normalize_username(username):
        if not isinstance(username, str):
            raise InvalidAuthInput("username is invalid")
        normalized = username.strip().lower()
        if not _USERNAME.fullmatch(normalized):
            raise InvalidAuthInput("username must be 3-32 letters, digits or underscores")
        return normalized

    @staticmethod
    def validate_password(password):
        if not isinstance(password, str):
            raise InvalidAuthInput("password is invalid")
        try:
            encoded = password.encode("utf-8")
        except UnicodeEncodeError:
            raise InvalidAuthInput("password is invalid")
        if len(encoded) < 12 or len(encoded) > 1024:
            raise InvalidAuthInput("password must be 12-1024 UTF-8 bytes")
        return password

    @staticmethod
    def _digest(token):
        return hashlib.sha256(token.encode("ascii")).digest()

    @staticmethod
    def _new_token():
        return secrets.token_urlsafe(_TOKEN_BYTES)

    @staticmethod
    def _audit(cursor, account_id, session_id, event_type, outcome, metadata=None):
        cursor.execute(
            """INSERT INTO fluxhub_auth_audit_event
               (account_id, session_id, event_type, outcome, metadata)
               VALUES (%s, %s, %s, %s, %s::jsonb)""",
            (account_id, session_id, event_type, outcome, json.dumps(metadata or {})),
        )

    @classmethod
    def _issue_session(cls, cursor, account_id, device_label=None, *, factor_receipt=None):
        from .factor_login import FactorRequired, active_consumer_factor
        # Central issuance guard covers signup, migration, password and passkey.
        # Only a consumed, as-yet-unused login proof can satisfy an active factor.
        cls.lock_account(cursor, account_id)
        factor_id = active_consumer_factor(cursor, account_id)
        if factor_id is not None:
            if factor_receipt is None:
                raise FactorRequired("authenticator proof required")
            challenge_digest, binding_digest = factor_receipt
            cursor.execute("""UPDATE mobster_factor_challenge
                SET session_issued_at=clock_timestamp()
                WHERE challenge_sha256=%s AND binding_sha256=%s
                  AND account_id=%s AND factor_id=%s AND purpose='consumer' AND kind='login'
                  AND consumed_at IS NOT NULL AND proof_verified_at IS NOT NULL AND session_issued_at IS NULL
                  AND expires_at>clock_timestamp()
                RETURNING factor_id""",
                (challenge_digest,binding_digest,account_id,factor_id))
            if not cursor.fetchone():
                raise FactorRequired("fresh authenticator proof required")
        elif factor_receipt is not None:
            raise FactorRequired("fresh sign-in required")
        session_id = uuid.uuid4()
        family_id = uuid.uuid4()
        access_token = cls._new_token()
        refresh_token = cls._new_token()
        cursor.execute(
            """INSERT INTO fluxhub_auth_session
               (session_id, account_id, access_token_sha256, access_expires_at, device_label, consumer_factor_id)
               VALUES (%s, %s, %s, now() + (%s * interval '1 minute'), %s, %s)""",
            (session_id, account_id, cls._digest(access_token), _ACCESS_MINUTES,
             device_label[:120] if isinstance(device_label, str) else None, factor_id),
        )
        cursor.execute(
            """INSERT INTO fluxhub_auth_refresh_token
               (token_sha256, session_id, family_id, expires_at)
               VALUES (%s, %s, %s, now() + (%s * interval '1 day'))""",
            (cls._digest(refresh_token), session_id, family_id, _REFRESH_DAYS),
        )
        cursor.execute(
            """SELECT access_expires_at FROM fluxhub_auth_session
               WHERE session_id = %s""", (session_id,)
        )
        access_expires_at = cursor.fetchone()[0]
        cursor.execute(
            """SELECT expires_at FROM fluxhub_auth_refresh_token
               WHERE token_sha256 = %s""", (cls._digest(refresh_token),)
        )
        refresh_expires_at = cursor.fetchone()[0]
        return {
            "accountId": str(account_id),
            "accessToken": access_token,
            "expiresAt": access_expires_at.isoformat(),
            "refreshToken": refresh_token,
            "refreshExpiresAt": refresh_expires_at.isoformat(),
        }, session_id

    def create_password_account(self, connection, username, password, device_label=None, *,
                                signup_service=None, signup_ticket=None, account_mode="public"):
        from .signup_privacy import validate_signup_mode, write_signup_privacy
        account_id = uuid.uuid4()
        if signup_service is not None:
            from .phone_signup import normalize_signup_username
            username = normalize_signup_username(username)
        if username is None:
            username = "m_" + account_id.hex[:24]
        else:
            username = self.normalize_username(username)
            if username.startswith("m_"):
                raise InvalidAuthInput("this username prefix is reserved")
        password = self.validate_password(password)
        try:
            with connection.cursor() as cursor:
                validate_signup_mode(cursor, account_mode)
                if signup_service is not None:
                    signup_service.require_ticket(cursor, signup_ticket)
                password_hash = self.password_hasher.hash(password)
                cursor.execute(
                    """INSERT INTO fluxhub_account
                       (account_id, username) VALUES (%s, %s)""",
                    (account_id, username),
                )
                write_signup_privacy(cursor, account_id, account_mode)
                if signup_service is not None:
                    signup_service.bind_account(cursor, account_id, signup_ticket)
                cursor.execute(
                    "INSERT INTO mobster_password_credential(account_id, password_hash) VALUES (%s, %s)",
                    (account_id, password_hash),
                )
                session, session_id = self._issue_session(cursor, account_id, device_label)
                self._audit(cursor, account_id, session_id, "account_created", "success",
                            {"credential": "password"})
            return {**session, "accountMode": account_mode}
        except Exception as exc:
            # PostgreSQL unique violation; do not reveal whether username exists
            # through a database-specific error body.
            if getattr(exc, "sqlstate", None) == "23505" or getattr(exc, "pgcode", None) == "23505":
                raise UsernameUnavailable("username unavailable") from None
            raise


    def create_username_session(self, connection, username, password, device_label=None, *,
                                factor_login=None, factor_capable=False):
        username = self.normalize_username(username)
        if not isinstance(password, str):
            raise InvalidCredentials("invalid username or password")
        try:
            if len(password.encode("utf-8")) > 1024:
                raise InvalidCredentials("invalid username or password")
        except UnicodeEncodeError:
            raise InvalidCredentials("invalid username or password")
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT account_id FROM fluxhub_account
                   WHERE username = %s AND account_status = 'active' FOR UPDATE""",
                (username,),
            )
            row = cursor.fetchone()
            credential = None
            if row:
                cursor.execute("SELECT password_hash FROM mobster_password_credential WHERE account_id = %s", (row[0],))
                credential = cursor.fetchone()
            stored_hash = credential[0] if credential else self._dummy_hash
            verified = False
            try:
                verified = self.password_hasher.verify(stored_hash, password)
            except (VerifyMismatchError, VerificationError, InvalidHashError, HashingError):
                verified = False
            if not credential or not verified:
                self._audit(cursor, row[0] if row else None, None,
                            "password_login_failed", "failure")
                raise InvalidCredentials("invalid username or password")
            account_id = row[0]
            if self.password_hasher.check_needs_rehash(stored_hash):
                cursor.execute(
                    "UPDATE mobster_password_credential SET password_hash = %s, updated_at = now() WHERE account_id = %s",
                    (self.password_hasher.hash(password), account_id),
                )
            from .factor_login import issue_primary_or_challenge
            session, session_id = issue_primary_or_challenge(connection,cursor,account_id,device_label,
                                                              factor_login,factor_capable)
            if session_id is not None:
                self._audit(cursor, account_id, session_id,
                            "password_login_succeeded", "success")
            return session

    @staticmethod
    def lock_account(cursor, account_id):
        cursor.execute(
            "SELECT 1 FROM fluxhub_account WHERE account_id = %s AND account_status = 'active' FOR UPDATE",
            (account_id,),
        )
        if not cursor.fetchone():
            raise InvalidCredentials("account unavailable")

    @staticmethod
    def revoke_account_sessions(cursor, account_id):
        # Both access and refresh verification check the parent session's revocation.
        cursor.execute(
            "UPDATE fluxhub_auth_session SET revoked_at = now() WHERE account_id = %s AND revoked_at IS NULL",
            (account_id,),
        )
        # Password/passkey changes invalidate already verified primary
        # continuations as well as issued sessions.
        cursor.execute("""UPDATE mobster_factor_challenge SET consumed_at=clock_timestamp()
            WHERE account_id=%s AND purpose='consumer' AND consumed_at IS NULL""", (account_id,))
        cursor.execute("DELETE FROM mobster_factor_reset_ticket WHERE account_id=%s", (account_id,))

    @classmethod
    def confirm_session(cls, connection, account_id, access_token, proof_token):
        """Bind a second, recently authenticated Mobster session to this session."""
        if not isinstance(proof_token, str) or not proof_token.isascii() or not 32 <= len(proof_token) <= 2048:
            raise InvalidCredentials("confirm your identity again")
        with connection.cursor() as cursor:
            cls.lock_account(cursor, account_id)
            cursor.execute(
                """UPDATE fluxhub_auth_session current_session SET step_up_at = now()
                   FROM fluxhub_auth_session proof
                   WHERE current_session.account_id = %s AND current_session.access_token_sha256 = %s
                     AND current_session.revoked_at IS NULL AND current_session.access_expires_at > now()
                     AND proof.account_id = current_session.account_id
                     AND proof.access_token_sha256 = %s AND proof.session_id <> current_session.session_id
                     AND proof.created_at >= current_session.created_at
                     AND proof.created_at > now() - interval '5 minutes'
                     AND proof.revoked_at IS NULL AND proof.access_expires_at > now()
                     AND mobster_consumer_session_assured(current_session.account_id,current_session.consumer_factor_id)
                     AND mobster_consumer_session_assured(proof.account_id,proof.consumer_factor_id)
                   RETURNING proof.session_id""",
                (account_id, cls._digest(access_token), cls._digest(proof_token)),
            )
            row = cursor.fetchone()
            if not row:
                raise InvalidCredentials("confirm your identity again")
            cursor.execute("UPDATE fluxhub_auth_session SET revoked_at = now() WHERE session_id = %s", (row[0],))
        return {"confirmed": True}

    @classmethod
    def require_confirmation(cls, cursor, account_id, access_token):
        cls.lock_account(cursor, account_id)
        cursor.execute(
            """SELECT 1 FROM fluxhub_auth_session
               WHERE account_id = %s AND access_token_sha256 = %s AND revoked_at IS NULL
                 AND access_expires_at > now() AND step_up_at > now() - interval '5 minutes'
                 AND mobster_consumer_session_assured(account_id,consumer_factor_id)""",
            (account_id, cls._digest(access_token)),
        )
        if not cursor.fetchone():
            raise InvalidCredentials("confirm your identity again")

    def change_password(self, connection, account_id, access_token, password):
        password_hash = None if password is None else self.password_hasher.hash(self.validate_password(password))
        with connection.cursor() as cursor:
            self.require_confirmation(cursor, account_id, access_token)
            if password_hash is None:
                cursor.execute(
                    "SELECT 1 FROM fluxhub_passkey_credential WHERE account_id = %s AND revoked_at IS NULL LIMIT 1",
                    (account_id,),
                )
                if not cursor.fetchone():
                    raise InvalidAuthInput("add a passkey before removing your password")
                cursor.execute("DELETE FROM mobster_password_credential WHERE account_id = %s", (account_id,))
            else:
                cursor.execute(
                    """INSERT INTO mobster_password_credential(account_id, password_hash) VALUES (%s, %s)
                       ON CONFLICT (account_id) DO UPDATE SET password_hash = excluded.password_hash, updated_at = now()""",
                    (account_id, password_hash),
                )
            self.revoke_account_sessions(cursor, account_id)
            self._audit(cursor, account_id, None, "credential_changed", "success", {"action": "password_changed"})
        return {"passwordEnabled": password_hash is not None}

    def rotate_refresh_token(self, connection, refresh_token):
        if not isinstance(refresh_token, str) or not 32 <= len(refresh_token) <= 2048:
            raise InvalidCredentials("invalid refresh token")
        try:
            digest = self._digest(refresh_token)
        except UnicodeEncodeError:
            raise InvalidCredentials("invalid refresh token")
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT r.session_id, r.family_id, r.expires_at, r.consumed_at,
                          r.revoked_at, s.account_id, s.revoked_at
                   FROM fluxhub_auth_refresh_token r
                   JOIN fluxhub_auth_session s ON s.session_id = r.session_id
                   WHERE r.token_sha256 = %s
                     AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id)
                   FOR UPDATE OF r, s""",
                (digest,),
            )
            row = cursor.fetchone()
            if not row:
                raise InvalidCredentials("invalid refresh token")
            session_id, family_id, expires_at, consumed_at, token_revoked, account_id, session_revoked = row
            if consumed_at is not None:
                cursor.execute(
                    """UPDATE fluxhub_auth_refresh_token
                       SET revoked_at = COALESCE(revoked_at, now())
                       WHERE family_id = %s""", (family_id,)
                )
                cursor.execute(
                    """UPDATE fluxhub_auth_session s SET revoked_at = COALESCE(s.revoked_at, now())
                       FROM fluxhub_auth_refresh_token r
                       WHERE r.family_id = %s AND r.session_id = s.session_id""",
                    (family_id,),
                )
                self._audit(cursor, account_id, session_id,
                            "refresh_reuse_detected", "blocked")
                raise RefreshReplayDetected("refresh token reuse detected")
            if token_revoked is not None or session_revoked is not None:
                raise InvalidCredentials("invalid refresh token")
            cursor.execute(
                "SELECT (%s > now())", (expires_at,)
            )
            if not cursor.fetchone()[0]:
                raise InvalidCredentials("invalid refresh token")
            cursor.execute(
                """UPDATE fluxhub_auth_refresh_token SET consumed_at = now()
                   WHERE token_sha256 = %s AND consumed_at IS NULL AND revoked_at IS NULL""",
                (digest,),
            )
            if getattr(cursor, "rowcount", 1) != 1:
                raise RefreshReplayDetected("refresh token reuse detected")
            access_token = self._new_token()
            next_refresh = self._new_token()
            cursor.execute(
                """UPDATE fluxhub_auth_session
                   SET access_token_sha256 = %s,
                       access_expires_at = now() + (%s * interval '1 minute'),
                       last_used_at = now()
                   WHERE session_id = %s AND revoked_at IS NULL""",
                (self._digest(access_token), _ACCESS_MINUTES, session_id),
            )
            cursor.execute(
                """INSERT INTO fluxhub_auth_refresh_token
                   (token_sha256, session_id, family_id, expires_at)
                   VALUES (%s, %s, %s, now() + (%s * interval '1 day'))""",
                (self._digest(next_refresh), session_id, family_id, _REFRESH_DAYS),
            )
            cursor.execute(
                """SELECT access_expires_at FROM fluxhub_auth_session
                   WHERE session_id = %s""", (session_id,)
            )
            access_expiry = cursor.fetchone()[0]
            cursor.execute(
                """SELECT expires_at FROM fluxhub_auth_refresh_token
                   WHERE token_sha256 = %s""", (self._digest(next_refresh),)
            )
            refresh_expiry = cursor.fetchone()[0]
            self._audit(cursor, account_id, session_id, "session_refreshed", "success")
            return {
                "accountId": str(account_id),
                "accessToken": access_token,
                "expiresAt": access_expiry.isoformat(),
                "refreshToken": next_refresh,
                "refreshExpiresAt": refresh_expiry.isoformat(),
            }

    @staticmethod
    def authenticate_access_token(connection, access_token):
        if not isinstance(access_token, str) or not 32 <= len(access_token) <= 2048:
            return None
        try:
            digest = hashlib.sha256(access_token.encode("ascii")).digest()
        except UnicodeEncodeError:
            return None
        # last_used_at is activity metadata, not a credential lifetime or
        # an authorization cache. Always validate the current digest, expiry,
        # revocation and owner status directly in PostgreSQL.
        lookup = """SELECT s.account_id,
                          (s.last_used_at IS NULL OR
                           s.last_used_at <= now() - interval '60 seconds') AS touch_due
                   FROM fluxhub_auth_session s
                   JOIN fluxhub_account a ON a.account_id = s.account_id
                   WHERE s.access_token_sha256 = %s
                     AND s.revoked_at IS NULL
                     AND s.access_expires_at > now()
                     AND a.account_status = 'active'
                     AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id)"""
        with connection.cursor() as cursor:
            cursor.execute(lookup, (digest,))
            row = cursor.fetchone()
            if not row:
                return None
            if not row[1]:
                return str(row[0])
            # Recheck every gate and the touch boundary under the UPDATE.
            # Concurrent requests cannot repeatedly write the same session.
            cursor.execute(
                """UPDATE fluxhub_auth_session s SET last_used_at = now()
                   FROM fluxhub_account a
                   WHERE a.account_id = s.account_id
                     AND s.access_token_sha256 = %s
                     AND s.revoked_at IS NULL
                     AND s.access_expires_at > now()
                     AND a.account_status = 'active'
                     AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id)
                     AND (s.last_used_at IS NULL OR
                          s.last_used_at <= now() - interval '60 seconds')
                   RETURNING s.account_id""",
                (digest,),
            )
            touched = cursor.fetchone()
            if touched:
                return str(touched[0])
            # Either another request already touched the session, or the
            # credential/owner changed between statements. Do not return the
            # earlier authorization in that race; validate once more.
            cursor.execute(lookup, (digest,))
            current = cursor.fetchone()
            return str(current[0]) if current else None

    @staticmethod
    def revoke_session(connection, access_token):
        if not isinstance(access_token, str) or not 32 <= len(access_token) <= 2048:
            return False
        try:
            raw_token = access_token.encode("ascii")
        except UnicodeEncodeError:
            return False
        digest = hashlib.sha256(raw_token).digest()
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE fluxhub_auth_session SET revoked_at = now()
                   WHERE access_token_sha256 = %s AND revoked_at IS NULL
                   RETURNING session_id, account_id""", (digest,)
            )
            row = cursor.fetchone()
            if not row:
                return False
            session_id, account_id = row
            cursor.execute(
                """UPDATE fluxhub_auth_refresh_token SET revoked_at = now()
                   WHERE session_id = %s AND revoked_at IS NULL""", (session_id,)
            )
            cursor.execute(
                "INSERT INTO fluxhub_auth_audit_event (account_id, session_id, event_type, outcome) VALUES (%s, %s, 'session_revoked', 'success')",
                (account_id, session_id),
            )
            return True


def build_bearer_verifier(connection_factory, service=None):
    """Create the callback expected by FeedHttpApi; each check uses its own DB connection."""
    auth_service = service or PasswordAuthService()

    def verify(token):
        connection = connection_factory()
        try:
            account_id = auth_service.authenticate_access_token(connection, token)
            connection.commit()
            return account_id
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    return verify
