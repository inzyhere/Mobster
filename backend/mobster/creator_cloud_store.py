"""Server-side encrypted creator storage and provider-scoped token rotation."""
from __future__ import annotations

from contextlib import nullcontext
import base64
import hashlib
import json
import os
import re
import secrets
import time
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .creator_cloud_onboarding import CloudConsentError, CloudReauthorizationRequired, _owner

_STATE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_PROVIDERS = frozenset({"cloudflare_r2", "backblaze_b2", "terabox"})


class CredentialVault:
    """AES-256-GCM; authenticate the record identity as well as the bytes."""
    def __init__(self, key):
        if not isinstance(key, bytes) or len(key) != 32:
            raise CloudConsentError("creator cloud encryption key unavailable")
        self._cipher = AESGCM(key)

    @classmethod
    def from_environment(cls):
        try:
            value = os.environ["MOBSTER_CREATOR_CLOUD_KEY"]
            key = base64.b64decode(value, altchars=b"-_", validate=True)
        except (KeyError, ValueError, TypeError):
            raise CloudConsentError("creator cloud encryption key unavailable") from None
        return cls(key)

    def seal(self, value, *, context):
        nonce = secrets.token_bytes(12)
        raw = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()
        if len(raw) > 65536:
            raise CloudConsentError("creator cloud credential too large")
        return b"\x01" + nonce + self._cipher.encrypt(nonce, raw, context.encode())

    def open(self, value, *, context):
        raw = bytes(value)
        if len(raw) < 30 or raw[0] != 1:
            raise CloudConsentError("creator cloud credential unavailable")
        try:
            return json.loads(self._cipher.decrypt(raw[1:13], raw[13:], context.encode()))
        except (InvalidTag, ValueError, UnicodeError):
            raise CloudConsentError("creator cloud credential unavailable") from None


def _state_digest(state):
    if not isinstance(state, str) or not _STATE.fullmatch(state):
        raise CloudConsentError("invalid or expired authorization")
    return hashlib.sha256(state.encode("ascii")).hexdigest()


def _context(kind, *parts):
    return json.dumps(["mobster-creator-cloud-v1", kind, *parts], separators=(",", ":"))


class CreatorCloudStore:
    def __init__(self, connection_factory, vault):
        self._connect = connection_factory
        self._vault = vault

    def save_attempt(self, attempt):
        owner = _owner(attempt.owner_account_id)
        digest = _state_digest(attempt.state)
        sealed = self._vault.seal(attempt.verifier,
            context=_context("attempt", owner, "cloudflare_r2", digest))
        # New attempts replace old ones for the same authenticated creator.
        with self._connect() as db, db.cursor() as cur:
            cur.execute("""INSERT INTO mobster_creator_cloud_attempt
                (state_digest, owner_account_id, provider, sealed_verifier, expires_at)
                VALUES (%s,%s,'cloudflare_r2',%s,clock_timestamp()+interval '10 minutes')
                ON CONFLICT (owner_account_id, provider) DO UPDATE SET
                state_digest=EXCLUDED.state_digest, sealed_verifier=EXCLUDED.sealed_verifier,
                created_at=clock_timestamp(), expires_at=clock_timestamp()+interval '10 minutes'""",
                (digest, owner, sealed))

    def consume_attempt(self, state):
        """Atomically delete and commit valid state before network exchange.

        The callback uses the persisted account, never an account ID from the
        redirect. A failed exchange requires restarting consent.
        """
        digest = _state_digest(state)
        with self._connect() as db, db.cursor() as cur:
            cur.execute("""DELETE FROM mobster_creator_cloud_attempt a
                USING fluxhub_account u WHERE a.state_digest=%s
                AND a.provider='cloudflare_r2' AND a.expires_at>clock_timestamp()
                AND u.account_id=a.owner_account_id AND u.account_status='active'
                RETURNING a.owner_account_id,a.sealed_verifier""", (digest,))
            row = cur.fetchone()
        if row is None:
            raise CloudConsentError("invalid or expired authorization")
        owner = _owner(row[0])
        verifier = self._vault.open(row[1],
            context=_context("attempt", owner, "cloudflare_r2", digest))
        return owner, verifier

    def save_authorization(self, owner, provider, verified_subject, credentials, *, transaction=None):
        """Persist only provider-verified account identity and scoped credentials.

        Authorization is not public-delivery readiness. No client-facing
        endpoint should expose this method directly.
        """
        owner = _owner(owner)
        if provider not in _PROVIDERS or not isinstance(verified_subject, str) or not (
            1 <= len(verified_subject) <= 512 and all(ord(c) >= 32 for c in verified_subject)
        ) or not isinstance(credentials, dict) or not credentials:
            raise CloudConsentError("invalid provider authorization")
        sealed = self._vault.seal(credentials,
            context=_context("connection", owner, provider, verified_subject))
        connection_id = str(uuid.uuid4())
        with (nullcontext(transaction) if transaction else self._connect()) as db, db.cursor() as cur:
            cur.execute("""SELECT account_id FROM fluxhub_account
                WHERE account_id=%s AND account_status='active' FOR UPDATE""", (owner,))
            if cur.fetchone() is None:
                raise CloudConsentError("creator account unavailable")
            cur.execute("""INSERT INTO mobster_creator_cloud_connection
                (connection_id,owner_account_id,provider,provider_subject,sealed_credentials)
                VALUES (%s,%s,%s,%s,%s)
                ON CONFLICT (owner_account_id,provider,provider_subject) DO UPDATE
                SET sealed_credentials=EXCLUDED.sealed_credentials,state='authorized',
                    updated_at=clock_timestamp() RETURNING connection_id""",
                (connection_id, owner, provider, verified_subject, sealed))
            result = str(cur.fetchone()[0])
        return result

    def list_connections(self, owner):
        owner = _owner(owner)
        with self._connect() as db, db.cursor() as cur:
            cur.execute("""SELECT connection_id,provider,state
                FROM mobster_creator_cloud_connection WHERE owner_account_id=%s
                ORDER BY created_at,connection_id""", (owner,))
            return [{"connectionId":str(row[0]),"provider":row[1],"state":row[2],
                     "publicUploadAvailable":False} for row in cur.fetchall()]

    def read_authorization(self, owner, connection_id):
        """Internal only. Resolve provider identity and credentials in one owner-scoped read."""
        owner, connection_id = _owner(owner), _owner(connection_id)
        with self._connect() as db, db.cursor() as cur:
            cur.execute("""SELECT provider,provider_subject,sealed_credentials
                FROM mobster_creator_cloud_connection WHERE owner_account_id=%s
                AND connection_id=%s AND state='authorized'""", (owner, connection_id))
            row = cur.fetchone()
        if not row:
            raise CloudConsentError("cloud connection unavailable")
        credentials = self._vault.open(row[2],
            context=_context("connection", owner, row[0], row[1]))
        return row[0], row[1], credentials

    def read_credentials(self, owner, connection_id):
        """Internal only. Never serialize its result to an HTTP client."""
        return self.read_authorization(owner, connection_id)[2]

    def refresh_authorization(self, owner, connection_id, refresh, *, now=None, expected_provider="cloudflare_r2",
                              expected_namespace=None):
        """Serialize refreshes across workers using the connection row lock.

        The network request is bounded. A successful rotation is committed
        before releasing the lock; an explicit invalid grant erases local
        credentials. A crash after remote rotation may require new consent.
        """
        owner, connection_id = _owner(owner), _owner(connection_id)
        expired = False
        result = None
        with self._connect() as db, db.cursor() as cur:
            cur.execute("""SELECT c.provider,c.provider_subject,c.sealed_credentials
                FROM mobster_creator_cloud_connection c
                JOIN fluxhub_account a ON a.account_id=c.owner_account_id
                WHERE c.owner_account_id=%s AND c.connection_id=%s
                AND c.state='authorized' AND a.account_status='active'
                FOR UPDATE OF c""", (owner, connection_id))
            row = cur.fetchone()
            if not row or row[0] != expected_provider:
                raise CloudConsentError("cloud connection unavailable")
            provider, subject, sealed = row
            context = _context("connection", owner, provider, subject)
            credentials = self._vault.open(sealed, context=context)
            if expected_namespace is not None and credentials.get("bucket_id") != expected_namespace:
                raise CloudConsentError("original cloud namespace unavailable")
            current = int(time.time()) if now is None else now
            expires = credentials.get("expires_at")
            if type(expires) is int and expires > current + 60:
                result = (provider, subject, credentials)
            else:
                try:
                    updated = refresh(credentials.get("refresh_token"))
                except CloudReauthorizationRequired:
                    cur.execute("""UPDATE mobster_creator_cloud_connection
                        SET state='revoked',sealed_credentials=NULL,updated_at=clock_timestamp()
                        WHERE owner_account_id=%s AND connection_id=%s""", (owner, connection_id))
                    if provider == "terabox":
                        hide_connection_media(cur, connection_id)
                    expired = True
                else:
                    updated = dict(updated, expires_at=current + updated["expires_in"])
                    sealed = self._vault.seal(updated, context=context)
                    cur.execute("""UPDATE mobster_creator_cloud_connection
                        SET sealed_credentials=%s,updated_at=clock_timestamp()
                        WHERE owner_account_id=%s AND connection_id=%s""",
                        (sealed, owner, connection_id))
                    result = (provider, subject, updated)
        if expired:
            raise CloudReauthorizationRequired("cloud authorization expired")
        return result

    def revoke_local(self, owner, connection_id):
        """Erase local credentials; provider-side revocation is a separate step."""
        owner, connection_id = _owner(owner), _owner(connection_id)
        with self._connect() as db, db.cursor() as cur:
            cur.execute("""UPDATE mobster_creator_cloud_connection SET state='revoked',
                sealed_credentials=NULL,updated_at=clock_timestamp()
                WHERE owner_account_id=%s AND connection_id=%s AND state='authorized'""",
                (owner, connection_id))
            return cur.rowcount == 1

    def cleanup_expired_attempts(self):
        with self._connect() as db, db.cursor() as cur:
            cur.execute("""DELETE FROM mobster_creator_cloud_attempt
                WHERE expires_at<=clock_timestamp()""")
            return cur.rowcount


def hide_connection_media(cur, connection_id):
    cur.execute("""UPDATE content_item SET availability_state='unavailable',updated_at=now()
        WHERE availability_state='available' AND content_id IN
        (SELECT p.content_id FROM mobster_creator_upload_publication p
         JOIN mobster_creator_multipart_session s USING(upload_id) WHERE s.connection_id=%s)""",
        (connection_id,))


def list_local_standard_connections(connect, owner):
    """Read owner-scoped metadata without loading provider credentials."""
    owner = _owner(owner)
    with connect() as db, db.cursor() as cur:
        cur.execute("SELECT to_regclass('mobster_creator_cloud_connection')")
        if not cur.fetchone()[0]:
            return []
        cur.execute("""SELECT connection_id,provider,state FROM mobster_creator_cloud_connection
            WHERE owner_account_id=%s AND provider IN ('backblaze_b2','cloudflare_r2')
            ORDER BY created_at,connection_id""", (owner,))
        return [{"connectionId": str(row[0]), "provider": row[1], "state": row[2],
                 "publicUploadAvailable": False} for row in cur.fetchall()]


def disconnect_standard_local(connect, owner, provider, cid):
    """Revoke only the selected owner's local connection, even without a vault."""
    owner, cid = _owner(owner), _owner(cid)
    if provider not in {"backblaze_b2", "cloudflare_r2"}:
        raise CloudConsentError("invalid provider")
    with connect() as db, db.cursor() as cur:
        cur.execute("""UPDATE mobster_creator_cloud_connection SET state='revoked',
            sealed_credentials=NULL,updated_at=clock_timestamp()
            WHERE owner_account_id=%s AND provider=%s AND connection_id=%s AND state='authorized'""",
            (owner, provider, cid))
        if cur.rowcount != 1:
            raise CloudConsentError("cloud connection unavailable")
        if provider == "cloudflare_r2":
            cur.execute("DELETE FROM mobster_creator_cloud_attempt WHERE owner_account_id=%s AND provider=%s",
                        (owner, provider))
        hide_connection_media(cur, cid)
    return {"state": "revoked"}
