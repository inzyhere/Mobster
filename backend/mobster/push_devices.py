"""Native session-bound device registration. Caller owns the transaction."""
import hashlib
import uuid
from .notification_service import _id


def _session(cur, account, bearer):
    # Recheck the actual session in this transaction, not merely its account
    # returned by the HTTP verifier. Serialize against logout and refresh.
    if not isinstance(bearer, str) or not 32 <= len(bearer) <= 2048 or not bearer.isascii():
        raise PermissionError("native sign-in required")
    cur.execute("""SELECT s.session_id FROM fluxhub_auth_session s
        JOIN fluxhub_account a ON a.account_id=s.account_id
        WHERE s.account_id=%s AND s.access_token_sha256=%s
          AND s.revoked_at IS NULL AND s.access_expires_at>now()
          AND a.account_status='active'
          AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id) FOR UPDATE OF s""",
        (_id(account), hashlib.sha256(bearer.encode("ascii")).digest()))
    row = cur.fetchone()
    if not row:
        raise PermissionError("native sign-in required")
    return row[0]


def _token(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 4096
            or any(not 33 <= ord(c) <= 126 for c in value)):
        raise ValueError("invalid push registration")
    return value


def register(connection, account, bearer, payload):
    if (not isinstance(payload, dict) or set(payload) != {"action", "token"}
            or payload["action"] != "register"):
        raise ValueError("invalid device registration")
    token = _token(payload["token"])
    digest = hashlib.sha256(token.encode("ascii")).digest()
    with connection.cursor() as cur:
        session = _session(cur, account, bearer)
        # Serialize claims on the digest; never transfer a registration from
        # another session even when a client presents its raw FCM token.
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                    ("mobster:push:"+digest.hex(),))
        cur.execute("SELECT session_id FROM mobster_push_device WHERE registration_sha256=%s",
                    (digest,))
        claimed = cur.fetchone()
        if claimed and claimed[0] != session:
            return {"registered": False, "reason": "registration_unavailable"}
        cur.execute("""INSERT INTO mobster_push_device
            (session_id,binding_id,registration_token,registration_sha256)
            VALUES (%s,%s,%s,%s)
            ON CONFLICT(session_id) DO UPDATE SET
                binding_id=CASE WHEN mobster_push_device.registration_sha256=EXCLUDED.registration_sha256
                    THEN mobster_push_device.binding_id ELSE EXCLUDED.binding_id END,
                registration_token=EXCLUDED.registration_token,
                registration_sha256=EXCLUDED.registration_sha256,
                last_registered_at=now()
            RETURNING binding_id""", (session, str(uuid.uuid4()), token, digest))
        binding = cur.fetchone()[0]
    return {"registered": True, "bindingId": str(binding)}


def revoke(connection, account, bearer, payload):
    if (not isinstance(payload, dict) or set(payload) != {"action", "bindingId"}
            or payload["action"] != "revoke"):
        raise ValueError("invalid device revocation")
    binding = _id(payload["bindingId"])
    with connection.cursor() as cur:
        session = _session(cur, account, bearer)
        # Idempotent and scoped to the actual current session/binding.
        cur.execute("DELETE FROM mobster_push_device WHERE session_id=%s AND binding_id=%s",
                    (session, binding))
    return {"accepted": True}


def registration_status(connection, account, bearer):
    """Current session only; never disclose token, binding, or another device."""
    with connection.cursor() as cur:
        session = _session(cur, account, bearer)
        cur.execute("SELECT EXISTS (SELECT 1 FROM mobster_push_device WHERE session_id=%s)", (session,))
        registered = bool(cur.fetchone()[0])
    return {"registered": registered}
