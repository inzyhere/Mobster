"""Trusted consumer-login continuation; enrollment remains unavailable.

The only public continuation accepts opaque primary-issued credentials; its
subject is selected from the database, not from username or account fields.
The primary credential verifier calls issue_or_challenge AFTER verification.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets

from .factor_crypto import FactorKeyring
from .factor_store import FactorStore


class FactorRequired(Exception):
    """No normal session may be issued without the active second factor."""


class FactorUnavailable(Exception):
    """Credential encryption/key custody not ready; fail closed for enrolled users."""


def active_consumer_factor(cursor, account_id):
    cursor.execute("""
        SELECT factor_id FROM mobster_auth_factor
         WHERE account_id=%s AND purpose='consumer' AND state='active'
        """,(account_id,))
    row=cursor.fetchone()
    return row[0] if row else None


def _opaque_digest(value):
    if not isinstance(value,str) or not value.isascii() or not 32<=len(value)<=128:
        return None
    return hashlib.sha256(value.encode("ascii")).digest()


def configured_factor_login(environ):
    """Use explicit versioned server secret, never the cursor/signing key."""
    raw=environ.get("MOBSTER_FACTOR_KEYRING_JSON","")
    active=environ.get("MOBSTER_FACTOR_ACTIVE_KEY_ID","")
    if not raw and not active:
        return None
    try:
        source=json.loads(raw)
        if not isinstance(source,dict) or not 1<=len(source)<=8:
            raise ValueError
        keys={key:base64.b64decode(value,validate=True) for key,value in source.items()}
        return ConsumerFactorLogin(FactorStore(FactorKeyring(keys,active)))
    except (TypeError,ValueError,UnicodeError):
        # Configuration values may contain secret keys.
        raise FactorUnavailable("authenticator key custody unavailable") from None


class ConsumerFactorLogin:
    def __init__(self, store):
        self.store=store

    def begin(self, connection, account_id):
        # This is invoked by the primary verifier, never from an anonymous
        # handle/UUID. The opaque binding token is independently random.
        binding_token=secrets.token_urlsafe(32)
        challenge=self.store.begin_proof(connection,account_id,"consumer","login",_opaque_digest(binding_token))
        if challenge is None:
            raise FactorRequired("fresh sign-in required")
        return {"mfaRequired":True,"challenge":challenge,"bindingToken":binding_token,"expiresInSeconds":180}

    def complete(self, connection, challenge, binding_token, code, device_label=None):
        from .auth_service import PasswordAuthService
        challenge_digest=_opaque_digest(challenge)
        binding=_opaque_digest(binding_token)
        if challenge_digest is None or binding is None:
            return None
        with connection.cursor() as cur:
            cur.execute("""SELECT account_id FROM mobster_factor_challenge
                WHERE challenge_sha256=%s AND binding_sha256=%s
                  AND purpose='consumer' AND kind='login' AND consumed_at IS NULL
                  AND expires_at>clock_timestamp()""",(challenge_digest,binding))
            found=cur.fetchone()
            if not found:
                return None
        account_id=found[0]
        proof=self.store.verify(connection,account_id,"consumer","login",binding,challenge,code)
        if not proof.accepted:
            return None  # caller commits attempts even on denial
        with connection.cursor() as cur:
            session,session_id=PasswordAuthService._issue_session(
                cur,account_id,device_label,factor_receipt=(challenge_digest,binding))
            PasswordAuthService._audit(cur,account_id,session_id,"authenticator_login_succeeded","success")
        return session


def issue_primary_or_challenge(connection,cursor,account_id,device_label,coordinator,capable):
    """Caller holds verified active account lock and owns transaction."""
    from .auth_service import PasswordAuthService
    if active_consumer_factor(cursor,account_id):
        if not capable:
            raise FactorRequired("update the app to complete authenticator sign-in")
        if coordinator is None:
            raise FactorUnavailable("authenticator verification unavailable")
        return coordinator.begin(connection,account_id),None
    return PasswordAuthService._issue_session(cursor,account_id,device_label)
