"""Room-scoped revocable authorization, independent of the media transport.

A trusted edge MUST check authorization on every manifest/segment request and
periodically on an existing publisher connection. This module alone exposes no media.
"""
import hashlib
import hmac
import os
import re
import secrets

from .native_live_control import (room_eligibility, ephemeral_camera_room, ephemeral_viewers,
    ephemeral_viewer_allowed, owner_pilot_only, public_pilot_viewers, identifier, LiveNotFound, LiveConflict)

_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_TTL = {"publish": 600, "view": 120}

# Static SQL shared by issuance and validation, never interpolated from a request.
_ACCESS = """(
    (%s = 'publish' AND c.creator_account_id = %s::uuid
     AND r.room_state IN ('scheduled','broadcasting')
     AND r.scheduled_start <= now() + interval '2 minutes')
    OR
    (%s = 'view' AND r.room_state = 'broadcasting'
     AND r.started_at <= now()
     AND r.heartbeat_at BETWEEN now() - interval '90 seconds' AND now()
     AND NOT EXISTS (SELECT 1 FROM account_block b
        WHERE (b.blocker_account_id = %s::uuid AND b.blocked_account_id = c.creator_account_id)
           OR (b.blocker_account_id = c.creator_account_id AND b.blocked_account_id = %s::uuid)))
) AND r.scheduled_end > now()"""


def enabled():
    return os.environ.get("MOBSTER_NATIVE_LIVE_GRANTS_ENABLED", "").lower() == "true"


def viewer_access_enabled(room_id):
    """One-room rollout gate shared by discovery, issuance, renewal and delivery."""
    return (enabled() and os.environ.get("MOBSTER_NATIVE_LIVE_CONTROL_ENABLED", "").lower() == "true"
            and os.environ.get("MOBSTER_NATIVE_LIVE_PLAYBACK_ENABLED") == "true"
            and os.environ.get("MOBSTER_NATIVE_LIVE_HLS_ROOM_ID") == room_id)


def authorized_edge(value):
    secret = os.environ.get("MOBSTER_NATIVE_LIVE_EDGE_TOKEN", "")
    ingest = os.environ.get("MOBSTER_NATIVE_LIVE_INGEST_TOKEN", "")
    return (32 <= len(secret) <= 256 and secret != ingest and 32 <= len(value) <= 256
            and hmac.compare_digest(secret.encode("utf-8"), value.encode("utf-8")))


def purpose(value):
    if not isinstance(value, str) or value not in _TTL:
        raise ValueError("invalid live grant purpose")
    return value


def digest(token):
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise ValueError("invalid live credential")
    return hashlib.sha256(token.encode("ascii")).digest()


class LiveGrantService:
    def __init__(self, connection):
        self.connection = connection

    def issue(self, owner, room_id, role, *, native_camera=False):
        owner, room_id, role = identifier(owner), identifier(room_id), purpose(role)
        if owner_pilot_only():
            slot = ephemeral_camera_room()
            if (slot is None or room_id != slot[0] or
                (role == "publish" and (owner != slot[1] or not native_camera)) or
                (role == "view" and not ephemeral_viewer_allowed(owner))):
                raise LiveNotFound("camera pilot grant unavailable")
        if native_camera and (role != "publish" or os.environ.get("MOBSTER_NATIVE_CAMERA_PUBLISHER_ENABLED") != "true"
                or os.environ.get("MOBSTER_NATIVE_CAMERA_ROOM_ID") != room_id):
            raise LiveNotFound("native camera publisher unavailable")
        if role == "view" and not viewer_access_enabled(room_id):
            raise LiveNotFound("live playback unavailable")
        token = secrets.token_urlsafe(32)
        # Locks serialize rotation against cancellation/end. Expiry is bounded
        # by the room end and uses database time rather than a client clock.
        with self.connection.cursor() as cur:
            cur.execute(f"""SELECT r.room_id FROM native_live_room r
              JOIN content_item c ON c.content_id=r.content_id
              JOIN fluxhub_account a ON a.account_id=c.creator_account_id
              JOIN fluxhub_account viewer ON viewer.account_id=%s AND viewer.account_status='active'
              WHERE r.room_id=%s AND {room_eligibility(viewer=owner, viewer_scoped=(role=="view"))} AND {_ACCESS}
              FOR UPDATE OF r""", (owner, room_id, role, owner, role, owner, owner))
            if not cur.fetchone():
                raise LiveNotFound("eligible room not found")
            cur.execute("""INSERT INTO native_live_grant(room_id,account_id,purpose,token_sha256,issued_at,expires_at)
                SELECT room_id,%s,%s,%s,now(),LEAST(scheduled_end, now() + %s * interval '1 second')
                FROM native_live_room WHERE room_id=%s AND scheduled_end>now()
                ON CONFLICT (room_id,account_id,purpose) DO UPDATE
                SET token_sha256=EXCLUDED.token_sha256,issued_at=EXCLUDED.issued_at,
                    expires_at=EXCLUDED.expires_at,revoked_at=NULL
                RETURNING expires_at""", (owner, role, digest(token), _TTL[role], room_id))
            row = cur.fetchone()
            if not row:
                raise LiveConflict("room expired")
        # Explicit one-room rollout only; never advertise playback simply
        # because a credential exists. The media host is client-configured.
        playback = "protected_hls" if role == "view" else "unavailable"
        return {"roomId": room_id, "purpose": role, "grant": token,
                "expiresAt": row[0].isoformat(), "playbackPolicy": playback,
                "publisherPolicy": (("native_wss_pilot" if os.environ.get("MOBSTER_NATIVE_CAMERA_WSS_ENABLED") == "true"
                    else "native_rtmps_pilot") if native_camera else "unavailable")}

    def renew_view(self, owner, room_id, token):
        """Extend the exact current viewer lease without invalidating in-flight HLS requests."""
        owner, room_id = identifier(owner), identifier(room_id)
        hashed = digest(token)
        if owner_pilot_only():
            slot = ephemeral_camera_room()
            if slot is None or room_id != slot[0] or not ephemeral_viewer_allowed(owner):
                raise LiveNotFound("camera pilot viewer unavailable")
        if not viewer_access_enabled(room_id):
            raise LiveNotFound("live playback unavailable")
        with self.connection.cursor() as cur:
            # Same room-first lock order as issuance. Never revive a revoked,
            # expired or replaced grant, and recheck current viewer eligibility.
            cur.execute(f"""SELECT r.room_id FROM native_live_room r
                JOIN content_item c ON c.content_id=r.content_id
                JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                JOIN fluxhub_account viewer ON viewer.account_id=%s AND viewer.account_status='active'
                WHERE r.room_id=%s AND {room_eligibility(viewer=owner, viewer_scoped=True)} AND {_ACCESS}
                FOR UPDATE OF r""", (owner, room_id, "view", owner, "view", owner, owner))
            if not cur.fetchone():
                raise LiveNotFound("eligible room not found")
            cur.execute("""UPDATE native_live_grant g
                SET expires_at=LEAST(r.scheduled_end, g.issued_at + interval '30 minutes',
                    now() + interval '120 seconds')
                FROM native_live_room r
                WHERE r.room_id=g.room_id AND g.room_id=%s AND g.account_id=%s
                  AND g.purpose='view' AND g.token_sha256=%s
                  AND g.revoked_at IS NULL AND g.expires_at>now()
                  AND g.issued_at + interval '30 minutes'>now()
                  AND r.scheduled_end>now()
                RETURNING g.expires_at""", (room_id, owner, hashed))
            row=cur.fetchone()
            if not row:
                raise PermissionError("viewer lease no longer renewable")
        return {"roomId":room_id,"purpose":"view","expiresAt":row[0].isoformat(),
                "playbackPolicy":"protected_hls"}

    def revoke(self, owner, room_id, role, *, grant=None):
        owner, room_id, role = identifier(owner), identifier(room_id), purpose(role)
        with self.connection.cursor() as cur:
            if grant is None:
                cur.execute("""UPDATE native_live_grant SET revoked_at=now()
                    WHERE room_id=%s AND account_id=%s AND purpose=%s AND revoked_at IS NULL""",
                    (room_id, owner, role))
            else:
                # Stop only the caller's exact session, not a newer rotated grant.
                cur.execute("""UPDATE native_live_grant SET revoked_at=now()
                    WHERE room_id=%s AND account_id=%s AND purpose=%s AND revoked_at IS NULL
                    AND token_sha256=%s""", (room_id, owner, role, digest(grant)))
                return {"revoked": True, "matched": cur.rowcount == 1}
        return {"revoked": True}

    def check(self, room_id, role, token):
        room_id, role = identifier(room_id), purpose(role)
        hashed = digest(token)
        if role == "view" and not viewer_access_enabled(room_id):
            raise PermissionError("live playback unavailable")
        # Never authorize using a cached result or only a cryptographic token:
        # recheck account, room lifecycle, rights, moderation and blocks.
        slot = ephemeral_camera_room()
        if owner_pilot_only() and (slot is None or room_id != slot[0]):
            raise PermissionError("camera pilot room unavailable")
        ephemeral_view_sql = "TRUE"
        if role == "view" and slot and room_id == slot[0] and not public_pilot_viewers():
            viewers = sorted(ephemeral_viewers())
            ephemeral_view_sql = ("(c.source_type<>'live_session' OR g.account_id IN (" +
                ",".join(f"'{v}'::uuid" for v in viewers)+"))" if viewers else "c.source_type<>'live_session'")
        with self.connection.cursor() as cur:
            cur.execute(f"""SELECT g.account_id,g.expires_at FROM native_live_grant g
                JOIN native_live_room r ON r.room_id=g.room_id
                JOIN content_item c ON c.content_id=r.content_id
                JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                JOIN fluxhub_account viewer ON viewer.account_id=g.account_id AND viewer.account_status='active'
                WHERE g.room_id=%s AND g.purpose=%s AND g.token_sha256=%s
                AND g.revoked_at IS NULL AND g.expires_at>now()
                AND {room_eligibility()} AND ({ephemeral_view_sql})
                AND (
                    (g.purpose='publish' AND c.creator_account_id=g.account_id
                     AND r.room_state IN ('scheduled','broadcasting')
                     AND r.scheduled_start<=now()+interval '2 minutes')
                    OR (g.purpose='view' AND r.room_state='broadcasting' AND r.started_at<=now()
                      AND r.heartbeat_at BETWEEN now()-interval '90 seconds' AND now()
                      AND NOT EXISTS (SELECT 1 FROM account_block b
                        WHERE (b.blocker_account_id=g.account_id AND b.blocked_account_id=c.creator_account_id)
                        OR (b.blocker_account_id=c.creator_account_id AND b.blocked_account_id=g.account_id)))
                ) AND r.scheduled_end>now()""", (room_id, role, hashed))
            row = cur.fetchone()
        if not row:
            raise PermissionError("live grant denied")
        return {"allowed": True, "roomId": room_id, "purpose": role,
                "accountId": str(row[0]), "expiresAt": row[1].isoformat()}
