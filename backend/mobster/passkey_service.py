"""WebAuthn passkey ceremonies for Mobster.

The relying-party ID and allowed origins are deployment configuration. They are
never derived from request Host/Origin headers. Challenges are short-lived,
purpose-bound and consumed before response verification.
"""
from __future__ import annotations

import base64
import json
import re
import uuid
from urllib.parse import urlsplit

from .auth_service import InvalidCredentials, PasswordAuthService, UsernameUnavailable


class InvalidPasskey(InvalidCredentials):
    pass


class PasskeyConflict(Exception):
    pass


class PasskeyAuthService:
    CHALLENGE_TTL_SECONDS = 300

    def __init__(self, *, rp_id, rp_name, expected_origins, related_origins=()):
        if not isinstance(rp_id, str):
            raise ValueError("a canonical WebAuthn RP ID is required")
        rp_id = rp_id.lower().rstrip(".")
        domain_pattern = r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(?:\.(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?))+"
        if not re.fullmatch(domain_pattern, rp_id):
            raise ValueError("RP ID must be a canonical DNS domain, without scheme or path")
        if not isinstance(rp_name, str) or not rp_name.strip():
            raise ValueError("a WebAuthn RP name is required")
        # Cross-domain browser ceremonies are opt-in, constrained to the two
        # owner-controlled web origins. Legacy origin configuration still cannot
        # silently authorize an unrelated domain.
        owned_web_origins = {"https://mobster.online", "https://m.mobster.online"}
        if not isinstance(related_origins, (tuple, list, set, frozenset)) or any(
                not isinstance(origin, str) or origin not in owned_web_origins
                for origin in related_origins):
            raise ValueError("related origins must be explicit Mobster web origins")
        self.related_origins = tuple(sorted(set(related_origins)))
        if isinstance(expected_origins, str):
            raise ValueError("expected_origins must be an explicit collection, not a string")
        origins = tuple(sorted({
            value.rstrip("/") if isinstance(value, str) and value.startswith("https://") else value
            for value in (*tuple(expected_origins or ()), *self.related_origins)
        }))
        def trusted_origin(value):
            if not isinstance(value, str) or len(value) > 255:
                return False
            if value in self.related_origins:
                return True
            if value.startswith("https://"):
                parsed = urlsplit(value)
                host = (parsed.hostname or "").lower().rstrip(".")
                return (
                    bool(host) and (host == rp_id or host.endswith("." + rp_id))
                    and not parsed.username and not parsed.password
                    and parsed.path in ("", "/") and not parsed.query and not parsed.fragment
                )
            if value.startswith("android:apk-key-hash:"):
                return bool(re.fullmatch(r"android:apk-key-hash:[A-Za-z0-9_-]{43}", value))
            return False
        if not origins or any(not trusted_origin(x) for x in origins):
            raise ValueError("configure trusted HTTPS web origins and/or verified Android APK-key-hash origins")
        if len(json.dumps(origins)) > 512:
            raise ValueError("configured WebAuthn origins exceed the challenge schema limit")
        self.rp_id = rp_id
        self.rp_name = rp_name.strip()
        self.expected_origins = origins

    @staticmethod
    def _load_webauthn():
        try:
            from webauthn import (
                generate_registration_options, generate_authentication_options,
                verify_registration_response, verify_authentication_response,
                options_to_json, base64url_to_bytes,
            )
            from webauthn.helpers.structs import (
                AuthenticatorSelectionCriteria, ResidentKeyRequirement,
                UserVerificationRequirement, PublicKeyCredentialDescriptor,
            )
        except ImportError as exc:
            raise RuntimeError("install backend/auth-requirements.txt to enable passkeys") from exc
        return {
            "generate_registration_options": generate_registration_options,
            "generate_authentication_options": generate_authentication_options,
            "verify_registration_response": verify_registration_response,
            "verify_authentication_response": verify_authentication_response,
            "options_to_json": options_to_json,
            "base64url_to_bytes": base64url_to_bytes,
            "AuthenticatorSelectionCriteria": AuthenticatorSelectionCriteria,
            "ResidentKeyRequirement": ResidentKeyRequirement,
            "UserVerificationRequirement": UserVerificationRequirement,
            "PublicKeyCredentialDescriptor": PublicKeyCredentialDescriptor,
        }

    @staticmethod
    def _audit(cursor, account_id, event_type, outcome, metadata=None):
        cursor.execute(
            """INSERT INTO fluxhub_auth_audit_event
               (account_id, event_type, outcome, metadata)
               VALUES (%s, %s, %s, %s::jsonb)""",
            (account_id, event_type, outcome, json.dumps(metadata or {})),
        )

    @staticmethod
    def _credential_transports(credential):
        values = credential.get("response", {}).get("transports", [])
        if not isinstance(values, list):
            return []
        allowed = {"usb", "nfc", "ble", "internal", "hybrid"}
        return sorted({v for v in values if isinstance(v, str) and v in allowed})

    def _save_challenge(self, cursor, *, challenge, purpose, account_id, username, challenge_id=None):
        challenge_id = challenge_id or uuid.uuid4()
        cursor.execute(
            """INSERT INTO fluxhub_passkey_challenge
               (challenge_id, challenge, purpose, account_id, username_hint,
                relying_party_id, expected_origin, expires_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s,
                       now() + (%s * interval '1 second'))""",
            (challenge_id, challenge, purpose, account_id, username,
             self.rp_id, json.dumps(self.expected_origins), self.CHALLENGE_TTL_SECONDS),
        )
        return str(challenge_id)

    def _registration_options(self, w, account_id, username, excluded):
        return w["generate_registration_options"](
            rp_id=self.rp_id, rp_name=self.rp_name, user_name=username,
            user_display_name=username, user_id=uuid.UUID(str(account_id)).bytes,
            authenticator_selection=w["AuthenticatorSelectionCriteria"](
                resident_key=w["ResidentKeyRequirement"].REQUIRED,
                user_verification=w["UserVerificationRequirement"].REQUIRED,
            ),
            exclude_credentials=excluded,
        )

    def begin_signup(self, connection, legacy_account=None, *, username=None,
                     signup_service=None, signup_ticket=None):
        w = self._load_webauthn()
        challenge_id = uuid.uuid4()
        account_id = legacy_account or challenge_id
        if signup_service is not None and legacy_account is None:
            from .phone_signup import normalize_signup_username
            username = normalize_signup_username(username)
        else:
            username = "m_" + challenge_id.hex[:24]
        with connection.cursor() as cursor:
            ticket_id = None
            if legacy_account is None and signup_service is not None:
                ticket_id, _ = signup_service.require_ticket(cursor, signup_ticket)
                cursor.execute("SELECT 1 FROM fluxhub_account WHERE username = %s", (username,))
                if cursor.fetchone():
                    raise UsernameUnavailable("username unavailable")
            if legacy_account:
                self._require_unmigrated(cursor, legacy_account)
                cursor.execute("SELECT username FROM fluxhub_account WHERE account_id = %s", (legacy_account,))
                username = cursor.fetchone()[0]
            options = self._registration_options(w, account_id, username, [])
            self._save_challenge(cursor, challenge=options.challenge, purpose="migration" if legacy_account else "signup",
                                 account_id=legacy_account, username=username, challenge_id=challenge_id)
            if ticket_id is not None:
                column = self._signup_ticket_column(signup_service)
                cursor.execute(f"UPDATE fluxhub_passkey_challenge SET {column} = %s WHERE challenge_id = %s",
                               (ticket_id, challenge_id))
        return {"challengeId": str(challenge_id), "publicKey": json.loads(w["options_to_json"](options))}

    @staticmethod
    def _signup_ticket_column(service):
        column = getattr(service, "challenge_ticket_column", "signup_ticket_id")
        if column not in {"signup_ticket_id", "email_signup_ticket_id"}:
            raise ValueError("invalid signup proof type")
        return column

    @staticmethod
    def _require_unmigrated(cursor, account_id):
        PasswordAuthService.lock_account(cursor, account_id)
        cursor.execute(
            """SELECT 1 FROM mobster_firebase_identity WHERE account_id = %s AND migrated_at IS NULL""",
            (account_id,),
        )
        if not cursor.fetchone():
            raise PasskeyConflict("account has already migrated")

    def begin_registration(self, connection, account_id, access_token):
        w = self._load_webauthn()
        with connection.cursor() as cursor:
            PasswordAuthService.require_confirmation(cursor, account_id, access_token)
            cursor.execute(
                "SELECT username FROM fluxhub_account WHERE account_id = %s AND account_status = 'active'",
                (account_id,),
            )
            account = cursor.fetchone()
            if not account:
                raise InvalidCredentials("authenticated account is unavailable")
            username = account[0]
            cursor.execute(
                """SELECT credential_id FROM fluxhub_passkey_credential
                   WHERE account_id = %s AND revoked_at IS NULL""", (account_id,)
            )
            excluded = [w["PublicKeyCredentialDescriptor"](id=row[0]) for row in cursor.fetchall()]
            options = self._registration_options(w, account_id, username, excluded)
            challenge_id = self._save_challenge(
                cursor, challenge=options.challenge, purpose="registration",
                account_id=account_id, username=username,
            )
            return {"challengeId": challenge_id, "publicKey": json.loads(w["options_to_json"](options))}

    def complete_registration(self, connection, account_id, access_token, challenge_id, credential, display_name=None, *, purpose="registration", device_label=None, signup_service=None, signup_ticket=None, account_mode="public"):
        w = self._load_webauthn()
        try:
            challenge_uuid = uuid.UUID(str(challenge_id))
        except (ValueError, TypeError, AttributeError):
            raise InvalidPasskey("invalid passkey ceremony")
        if not isinstance(credential, dict):
            raise InvalidPasskey("invalid passkey response")
        with connection.cursor() as cursor:
            if purpose == "registration":
                PasswordAuthService.require_confirmation(cursor, account_id, access_token)
            elif purpose == "migration":
                self._require_unmigrated(cursor, account_id)
            elif purpose != "signup" or account_id is not None:
                raise InvalidPasskey("invalid registration purpose")
            from .signup_privacy import validate_signup_mode, write_signup_privacy
            if purpose == "signup":
                validate_signup_mode(cursor, account_mode)
            elif account_mode != "public":
                raise InvalidPasskey("invalid registration purpose")
            ticket_id = None
            if purpose == "signup" and signup_service is not None:
                from .phone_signup import SignupProofRequired
                ticket_id, _ = signup_service.require_ticket(cursor, signup_ticket)
                column = self._signup_ticket_column(signup_service)
                cursor.execute(f"""SELECT {column} FROM fluxhub_passkey_challenge
                    WHERE challenge_id = %s AND purpose = 'signup' FOR UPDATE""", (challenge_uuid,))
                bound = cursor.fetchone()
                if not bound or bound[0] is None or str(bound[0]) != str(ticket_id):
                    raise SignupProofRequired("verify your signup identity first")
            cursor.execute(
                """SELECT challenge, relying_party_id, expected_origin, username_hint
                   FROM fluxhub_passkey_challenge
                   WHERE challenge_id = %s AND purpose = %s
                     AND account_id IS NOT DISTINCT FROM %s AND consumed_at IS NULL
                     AND expires_at > now()
                   FOR UPDATE""", (challenge_uuid, purpose, account_id)
            )
            row = cursor.fetchone()
            if not row:
                raise InvalidPasskey("invalid or expired passkey ceremony")
            cursor.execute(
                "UPDATE fluxhub_passkey_challenge SET consumed_at = now() WHERE challenge_id = %s",
                (challenge_uuid,),
            )
            challenge, rp_id, expected_origin, username = row
            try:
                verified = w["verify_registration_response"](
                    credential=credential, expected_challenge=bytes(challenge),
                    expected_origin=json.loads(expected_origin),
                    expected_rp_id=rp_id, require_user_verification=True,
                )
            except Exception as exc:
                self._audit(cursor, account_id, "passkey_registered", "failure")
                raise InvalidPasskey("passkey registration could not be verified") from exc
            if purpose == "signup":
                account_id = challenge_uuid
                cursor.execute(
                    """INSERT INTO fluxhub_account(account_id, username) VALUES (%s, %s)
                       ON CONFLICT (username) DO NOTHING RETURNING account_id""",
                    (account_id, username),
                )
                if not cursor.fetchone():
                    raise UsernameUnavailable("username unavailable")
                write_signup_privacy(cursor, account_id, account_mode)
                if signup_service is not None:
                    signup_service.bind_account(cursor, account_id, signup_ticket, ticket_id)
            cursor.execute(
                """INSERT INTO fluxhub_passkey_credential
                   (credential_id, account_id, public_key_cose, sign_count, transports, display_name)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   ON CONFLICT (credential_id) DO NOTHING RETURNING credential_id""",
                (verified.credential_id, account_id, verified.credential_public_key,
                 verified.sign_count, self._credential_transports(credential),
                 display_name[:80] if isinstance(display_name, str) else None),
            )
            if not cursor.fetchone():
                # Conflict rolls back the entire transaction, including any new account.
                raise PasskeyConflict("passkey is already registered")
            if purpose == "migration":
                cursor.execute(
                    "UPDATE mobster_firebase_identity SET migrated_at = now() WHERE account_id = %s",
                    (account_id,),
                )
            PasswordAuthService.revoke_account_sessions(cursor, account_id)
            self._audit(cursor, account_id, "passkey_registered", "success",
                        {"deviceType": str(verified.credential_device_type),
                         "backedUp": bool(verified.credential_backed_up)})
            if purpose != "registration":
                session, session_id = PasswordAuthService._issue_session(cursor, account_id, device_label)
                self._audit(cursor, account_id, "account_created" if purpose == "signup" else "credential_changed",
                            "success", {"sessionId": str(session_id)})
                return {**session, "username": username, **({"accountMode": account_mode} if purpose == "signup" else {})}
            return {"registered": True}

    def begin_authentication(self, connection, username):
        w = self._load_webauthn()
        username = None if username is None else PasswordAuthService.normalize_username(username)
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT a.account_id, c.credential_id, c.transports
                   FROM fluxhub_account a
                   LEFT JOIN fluxhub_passkey_credential c
                     ON c.account_id = a.account_id AND c.revoked_at IS NULL
                   WHERE a.username = %s AND a.account_status = 'active'
                   ORDER BY c.created_at""", (username,)
            )
            rows = cursor.fetchall()
            account_id = rows[0][0] if rows else None
            descriptors = [
                w["PublicKeyCredentialDescriptor"](id=row[1])
                for row in rows if row[1] is not None
            ]
            options = w["generate_authentication_options"](
                rp_id=self.rp_id, allow_credentials=descriptors,
                user_verification=w["UserVerificationRequirement"].REQUIRED,
            )
            challenge_id = self._save_challenge(
                cursor, challenge=options.challenge, purpose="authentication",
                account_id=account_id, username=username,
            )
            return {"challengeId": challenge_id, "publicKey": json.loads(w["options_to_json"](options))}

    def complete_authentication(self, connection, challenge_id, credential, device_label=None, *,
                                factor_login=None, factor_capable=False):
        w = self._load_webauthn()
        try:
            challenge_uuid = uuid.UUID(str(challenge_id))
            if not isinstance(credential, dict) or not isinstance(credential.get("id"), str):
                raise ValueError()
            credential_id = w["base64url_to_bytes"](credential["id"])
        except Exception:
            raise InvalidPasskey("invalid passkey ceremony")
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT challenge, account_id, username_hint, relying_party_id, expected_origin
                   FROM fluxhub_passkey_challenge
                   WHERE challenge_id = %s AND purpose = 'authentication'
                     AND consumed_at IS NULL AND expires_at > now()
                   FOR UPDATE""", (challenge_uuid,)
            )
            challenge_row = cursor.fetchone()
            if not challenge_row:
                raise InvalidPasskey("invalid or expired passkey ceremony")
            challenge, account_id, username, rp_id, expected_origin = challenge_row
            cursor.execute(
                "UPDATE fluxhub_passkey_challenge SET consumed_at = now() WHERE challenge_id = %s",
                (challenge_uuid,),
            )
            cursor.execute("SELECT account_id FROM fluxhub_passkey_credential WHERE credential_id = %s", (credential_id,))
            owner = cursor.fetchone()
            if not owner or (username is not None and str(owner[0]) != str(account_id)):
                raise InvalidPasskey("invalid username or passkey")
            account_id = owner[0]
            PasswordAuthService.lock_account(cursor, account_id)
            cursor.execute(
                """SELECT c.account_id, c.public_key_cose, c.sign_count
                   FROM fluxhub_passkey_credential c
                   JOIN fluxhub_account a ON a.account_id = c.account_id
                   WHERE c.credential_id = %s AND c.revoked_at IS NULL
                     AND a.account_status = 'active'
                   FOR UPDATE OF c""", (credential_id,)
            )
            row = cursor.fetchone()
            if not row or account_id is None or str(row[0]) != str(account_id):
                self._audit(cursor, account_id, "passkey_login_failed", "failure")
                raise InvalidPasskey("invalid username or passkey")
            response_data = credential.get("response")
            if not isinstance(response_data, dict):
                self._audit(cursor, account_id, "passkey_login_failed", "failure")
                raise InvalidPasskey("invalid username or passkey")
            user_handle = response_data.get("userHandle")
            if username is None and user_handle is None:
                raise InvalidPasskey("missing passkey user handle")
            if user_handle is not None:
                try:
                    supplied_handle = w["base64url_to_bytes"](user_handle)
                except Exception:
                    supplied_handle = None
                if supplied_handle != uuid.UUID(str(account_id)).bytes:
                    self._audit(cursor, account_id, "passkey_login_failed", "failure")
                    raise InvalidPasskey("invalid username or passkey")
            try:
                verified = w["verify_authentication_response"](
                    credential=credential, expected_challenge=bytes(challenge),
                    expected_origin=json.loads(expected_origin), expected_rp_id=rp_id,
                    credential_public_key=bytes(row[1]),
                    credential_current_sign_count=row[2], require_user_verification=True,
                )
            except Exception as exc:
                self._audit(cursor, account_id, "passkey_login_failed", "failure")
                raise InvalidPasskey("invalid username or passkey") from exc
            cursor.execute(
                """UPDATE fluxhub_passkey_credential
                   SET sign_count = %s, last_used_at = now()
                   WHERE credential_id = %s AND revoked_at IS NULL""",
                (verified.new_sign_count, credential_id),
            )
            from .factor_login import issue_primary_or_challenge
            session, session_id = issue_primary_or_challenge(connection,cursor,account_id,device_label,
                                                              factor_login,factor_capable)
            if session_id is not None:
                self._audit(cursor, account_id, "passkey_login_succeeded", "success",
                            {"sessionId": str(session_id)})
            return session


    @staticmethod
    def _credential_id_text(value):
        return base64.urlsafe_b64encode(bytes(value)).decode("ascii").rstrip("=")

    def list_credentials(self, connection, account_id):
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT EXISTS (SELECT 1 FROM mobster_password_credential p WHERE p.account_id = fluxhub_account.account_id), recovery_email, recovery_email_verified_at
                   FROM fluxhub_account WHERE account_id = %s AND account_status = 'active'""",
                (account_id,),
            )
            account = cursor.fetchone()
            if not account:
                raise InvalidCredentials("authenticated account is unavailable")
            cursor.execute(
                """SELECT credential_id, display_name, transports, created_at, last_used_at
                   FROM fluxhub_passkey_credential
                   WHERE account_id = %s AND revoked_at IS NULL
                   ORDER BY created_at""",
                (account_id,),
            )
            passkeys = []
            for row in cursor.fetchall():
                passkeys.append({
                    "credentialId": self._credential_id_text(row[0]),
                    "displayName": row[1],
                    "transports": list(row[2] or []),
                    "createdAt": row[3].isoformat(),
                    "lastUsedAt": row[4].isoformat() if row[4] else None,
                })
            return {
                "passwordEnabled": bool(account[0]),
                "recoveryEmail": account[1],
                "recoveryEmailVerified": account[2] is not None,
                "passkeys": passkeys,
            }

    def revoke_credential(self, connection, account_id, access_token, credential_id):
        if not isinstance(credential_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,1400}", credential_id):
            raise InvalidPasskey("invalid passkey identifier")
        try:
            raw_id = base64.urlsafe_b64decode(
                credential_id + "=" * (-len(credential_id) % 4)
            )
        except Exception as exc:
            raise InvalidPasskey("invalid passkey identifier") from exc
        if (
            not raw_id or len(raw_id) > 1024
            or self._credential_id_text(raw_id) != credential_id
        ):
            raise InvalidPasskey("invalid passkey identifier")
        with connection.cursor() as cursor:
            PasswordAuthService.require_confirmation(cursor, account_id, access_token)
            cursor.execute(
                """SELECT EXISTS (SELECT 1 FROM mobster_password_credential p WHERE p.account_id = fluxhub_account.account_id)
                   FROM fluxhub_account
                   WHERE account_id = %s AND account_status = 'active'
                   FOR UPDATE""",
                (account_id,),
            )
            account = cursor.fetchone()
            if not account:
                raise InvalidCredentials("authenticated account is unavailable")
            cursor.execute(
                """SELECT credential_id FROM fluxhub_passkey_credential
                   WHERE credential_id = %s AND account_id = %s
                     AND revoked_at IS NULL FOR UPDATE""",
                (raw_id, account_id),
            )
            credential = cursor.fetchone()
            if not credential:
                raise InvalidPasskey("passkey not found")
            cursor.execute(
                """SELECT count(*) FROM fluxhub_passkey_credential
                   WHERE account_id = %s AND revoked_at IS NULL""",
                (account_id,),
            )
            active_count = cursor.fetchone()[0]
            if not account[0] and active_count <= 1:
                raise PasskeyConflict("add another sign-in method before removing the last passkey")
            cursor.execute(
                """UPDATE fluxhub_passkey_credential SET revoked_at = now()
                   WHERE credential_id = %s AND account_id = %s AND revoked_at IS NULL""",
                (raw_id, account_id),
            )
            PasswordAuthService.revoke_account_sessions(cursor, account_id)
            self._audit(
                cursor, account_id, "credential_changed", "success",
                {"action": "passkey_revoked"},
            )
            return {"revoked": True}
