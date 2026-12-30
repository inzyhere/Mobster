"""Room-scoped revocable authorization, independent of the media transport.

A trusted edge MUST check authorization on every manifest/segment request and
periodically on an existing publisher connection. This module alone exposes no media.
"""
import hashlib
import hmac
import os
import re
import secrets
from datetime import timedelta

from . import live_rotation as rotation
from .native_live_control import (room_eligibility, ephemeral_camera_room, ephemeral_viewers,
    ephemeral_viewer_allowed, ephemeral_capacity, camera_admissions, owner_pilot_only, public_pilot_viewers, identifier, LiveNotFound, LiveConflict)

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


def viewer_access_enabled(room_id, *, activation=False, cursor=None, slot_verified=False):
    """Capability hint; issuing and checking grants additionally rechecks SQL."""
    if rotation.enabled():
        pinned=ephemeral_camera_room(room_id=room_id)
        if not activation or pinned is None:
            return False
        if slot_verified:
            return True
        if cursor is None:
            return False
        row=rotation.slot(cursor)
        return bool(row and str(row[0])==room_id and row[2] is not None and
                    row[3]>row[6]-timedelta(seconds=rotation.FRESH_SECONDS) and row[4]=="broadcasting")
    if (os.getenv("MOBSTER_NATIVE_EPHEMERAL_LIVE_ENABLED") == "true" and
            os.getenv("MOBSTER_NATIVE_CAMERA_ROOM_ID") == room_id and
            (ephemeral_camera_room() is None or not activation)):
        return False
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


def _ephemeral(room_id):
    slot = ephemeral_camera_room(room_id=room_id)
    return bool(slot and slot[0] == room_id)


def _session(cur, account, token):
    """Bind new camera grants to the exact authenticated native session."""
    if not isinstance(token, str) or not 1 <= len(token) <= 256:
        raise PermissionError("native session required")
    try:
        hashed = hashlib.sha256(token.encode("ascii")).digest()
    except UnicodeEncodeError:
        raise PermissionError("native session required") from None
    cur.execute("""SELECT session_id FROM fluxhub_auth_session
        WHERE account_id=%s AND access_token_sha256=%s AND revoked_at IS NULL
          AND access_expires_at>now()
          AND mobster_consumer_session_assured(account_id,consumer_factor_id)""", (account,hashed))
    row = cur.fetchone()
    if not row:
        raise PermissionError("native session required")
    return row[0]


def _lease_slot(cur, room, owner):
    # Caller holds the room row lock: concurrent issuance cannot oversubscribe
    # the account-based cap even when several edges share the database.
    cap=ephemeral_capacity()
    cur.execute("""SELECT count(*) < %s OR (count(*) <= %s AND
        COALESCE(bool_or(account_id=%s),false))
        FROM mobster_live_viewer_lease WHERE room_id=%s AND expires_at>now()""",
        (cap,cap,owner,room))
    if not cur.fetchone()[0]:
        raise LiveConflict("live viewer capacity reached")


def _save_lease(cur, room, owner, expiry):
    cur.execute("""INSERT INTO mobster_live_viewer_lease(room_id,account_id,expires_at)
        VALUES (%s,%s,%s) ON CONFLICT(room_id,account_id) DO UPDATE
        SET expires_at=EXCLUDED.expires_at""", (room,owner,expiry))


class LiveGrantService:
    def __init__(self, connection):
        self.connection = connection

    def issue(self, owner, room_id, role, *, native_camera=False, session_token=None):
        owner, room_id, role = identifier(owner), identifier(room_id), purpose(role)
        if owner_pilot_only():
            slot = ephemeral_camera_room(room_id=room_id)
            if (slot is None or room_id != slot[0] or
                (role == "publish" and (owner != slot[1] or not native_camera)) or
                (role == "view" and not ephemeral_viewer_allowed(owner))):
                raise LiveNotFound("camera pilot grant unavailable")
        ephemeral = _ephemeral(room_id)
        if ephemeral and ((role == "publish" and not native_camera) or
                          (role == "view" and not ephemeral_viewer_allowed(owner))):
            raise LiveNotFound("camera pilot grant unavailable")
        if native_camera and os.getenv("MOBSTER_NATIVE_EPHEMERAL_LIVE_ENABLED")=="true" and not ephemeral:
            raise LiveNotFound("camera capacity or authorization unavailable")
        if native_camera and (role != "publish" or os.environ.get("MOBSTER_NATIVE_CAMERA_PUBLISHER_ENABLED") != "true"
                or (not rotation.enabled() and os.environ.get("MOBSTER_NATIVE_CAMERA_ROOM_ID") != room_id)):
            raise LiveNotFound("native camera publisher unavailable")

        token = secrets.token_urlsafe(32)
        startup_check = """AND ((r.room_state='broadcasting' AND r.heartbeat_at>now()-interval '30 seconds') OR
            (r.room_state='scheduled' AND r.startup_deadline>now()))""" if ephemeral and role=="publish" else ""
        # Locks serialize rotation against cancellation/end. Expiry is bounded
        # by the room end and uses database time rather than a client clock.
        with self.connection.cursor() as cur:
            activated=camera_admissions(cur)
            if (ephemeral and not activated) or (role=="view" and not viewer_access_enabled(room_id,activation=activated,slot_verified=True)):
                raise LiveNotFound("live playback unavailable")
            cur.execute(f"""SELECT r.room_id FROM native_live_room r
              JOIN content_item c ON c.content_id=r.content_id
              JOIN fluxhub_account a ON a.account_id=c.creator_account_id
              JOIN fluxhub_account viewer ON viewer.account_id=%s AND viewer.account_status='active'
              WHERE r.room_id=%s AND {room_eligibility(viewer=owner, viewer_scoped=(role=="view"),activation=activated)} AND {_ACCESS} {startup_check}
              FOR UPDATE OF r""", (owner, room_id, role, owner, role, owner, owner))
            if not cur.fetchone():
                raise LiveNotFound("eligible room not found")
            session_id = _session(cur, owner, session_token) if ephemeral else None
            if ephemeral and role == "view":
                _lease_slot(cur,room_id,owner)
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
            if ephemeral:
                cur.execute("""UPDATE native_live_grant SET session_id=%s
                    WHERE room_id=%s AND account_id=%s AND purpose=%s""", (session_id,room_id,owner,role))
                if role == "view":
                    _save_lease(cur,room_id,owner,row[0])
        # Explicit one-room rollout only; never advertise playback simply
        # because a credential exists. The media host is client-configured.
        playback = "protected_hls" if role == "view" else "unavailable"
        return {"roomId": room_id, "purpose": role, "grant": token,
                "expiresAt": row[0].isoformat(), "playbackPolicy": playback,
                "publisherPolicy": (("native_wss_pilot" if os.environ.get("MOBSTER_NATIVE_CAMERA_WSS_ENABLED") == "true"
                    else "native_rtmps_pilot") if native_camera else "unavailable")}

    def renew_view(self, owner, room_id, token, *, session_token=None):
        """Extend the exact current viewer lease without invalidating in-flight HLS requests."""
        owner, room_id = identifier(owner), identifier(room_id)
        hashed = digest(token)
        ephemeral = _ephemeral(room_id)
        if owner_pilot_only():
            slot = ephemeral_camera_room(room_id=room_id)
            if slot is None or room_id != slot[0] or not ephemeral_viewer_allowed(owner):
                raise LiveNotFound("camera pilot viewer unavailable")
        with self.connection.cursor() as cur:
            activated=camera_admissions(cur)
            if (ephemeral and not activated) or not viewer_access_enabled(room_id,activation=activated,slot_verified=True):
                raise LiveNotFound("live playback unavailable")
            # Same room-first lock order as issuance. Never revive a revoked,
            # expired or replaced grant, and recheck current viewer eligibility.
            cur.execute(f"""SELECT r.room_id FROM native_live_room r
                JOIN content_item c ON c.content_id=r.content_id
                JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                JOIN fluxhub_account viewer ON viewer.account_id=%s AND viewer.account_status='active'
                WHERE r.room_id=%s AND {room_eligibility(viewer=owner, viewer_scoped=True,activation=activated)} AND {_ACCESS}
                FOR UPDATE OF r""", (owner, room_id, "view", owner, "view", owner, owner))
            if not cur.fetchone():
                raise LiveNotFound("eligible room not found")
            session_id = _session(cur, owner, session_token) if ephemeral else None
            if ephemeral:
                _lease_slot(cur,room_id,owner)
            session_check = """AND g.session_id=%s AND EXISTS (SELECT 1 FROM mobster_live_viewer_lease l
                WHERE l.room_id=g.room_id AND l.account_id=g.account_id AND l.expires_at>now())""" if ephemeral else ""
            args = (room_id, owner, hashed, session_id) if ephemeral else (room_id, owner, hashed)
            cur.execute(f"""UPDATE native_live_grant g
                SET expires_at=LEAST(r.scheduled_end, g.issued_at + interval '30 minutes',
                    now() + interval '120 seconds')
                FROM native_live_room r
                WHERE r.room_id=g.room_id AND g.room_id=%s AND g.account_id=%s
                  AND g.purpose='view' AND g.token_sha256=%s
                  AND g.revoked_at IS NULL AND g.expires_at>now()
                  AND g.issued_at + interval '30 minutes'>now()
                  AND r.scheduled_end>now() {session_check}
                RETURNING g.expires_at""", args)
            row=cur.fetchone()
            if not row:
                raise PermissionError("viewer lease no longer renewable")
            if ephemeral:
                _save_lease(cur,room_id,owner,row[0])
        return {"roomId":room_id,"purpose":"view","expiresAt":row[0].isoformat(),
                "playbackPolicy":"protected_hls"}

    def revoke(self, owner, room_id, role, *, grant=None):
        owner, room_id, role = identifier(owner), identifier(room_id), purpose(role)
        ephemeral = _ephemeral(room_id) and role == "view"
        with self.connection.cursor() as cur:
            if ephemeral:
                cur.execute("SELECT room_id FROM native_live_room WHERE room_id=%s FOR UPDATE", (room_id,))
                if not cur.fetchone():
                    return {"revoked": True, "matched": False} if grant is not None else {"revoked":True}
            if grant is None:
                cur.execute("""UPDATE native_live_grant SET revoked_at=now()
                    WHERE room_id=%s AND account_id=%s AND purpose=%s AND revoked_at IS NULL""",
                    (room_id, owner, role))
            else:
                # Stop only the caller's exact session, not a newer rotated grant.
                cur.execute("""UPDATE native_live_grant SET revoked_at=now()
                    WHERE room_id=%s AND account_id=%s AND purpose=%s AND revoked_at IS NULL
                    AND token_sha256=%s""", (room_id, owner, role, digest(grant)))
                matched=cur.rowcount == 1
                if ephemeral and matched:
                    cur.execute("DELETE FROM mobster_live_viewer_lease WHERE room_id=%s AND account_id=%s", (room_id,owner))
                return {"revoked": True, "matched": matched}
            if ephemeral:
                cur.execute("DELETE FROM mobster_live_viewer_lease WHERE room_id=%s AND account_id=%s", (room_id,owner))
        return {"revoked": True}

    def check(self, room_id, role, token):
        room_id, role = identifier(room_id), purpose(role)
        hashed = digest(token)
        # Never authorize using a cached result or only a cryptographic token:
        # recheck account, room lifecycle, rights, moderation and blocks.
        slot = ephemeral_camera_room(room_id=room_id)
        if owner_pilot_only() and (slot is None or room_id != slot[0]):
            raise PermissionError("camera pilot room unavailable")
        ephemeral_view_sql = "TRUE"
        ephemeral_session_sql = "TRUE"
        if slot and room_id == slot[0]:
            ephemeral_session_sql = """(c.source_type<>'live_session' OR (
                EXISTS(SELECT 1 FROM fluxhub_auth_session s WHERE s.session_id=g.session_id
                    AND s.account_id=g.account_id AND s.revoked_at IS NULL AND s.access_expires_at>now()
                    AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id))
                AND ((g.purpose='publish' AND ((r.room_state='broadcasting' AND r.heartbeat_at>now()-interval '30 seconds')
                    OR (r.room_state='scheduled' AND r.startup_deadline>now())))
                OR (g.purpose='view' AND mobster_live_allowed(r.room_id,g.account_id)
                    AND EXISTS(SELECT 1 FROM mobster_live_viewer_lease l WHERE l.room_id=g.room_id
                        AND l.account_id=g.account_id AND l.expires_at>now())))))"""
        if role == "view" and slot and room_id == slot[0] and not public_pilot_viewers():
            viewers = sorted(ephemeral_viewers())
            ephemeral_view_sql = ("(c.source_type<>'live_session' OR g.account_id IN (" +
                ",".join(f"'{v}'::uuid" for v in viewers)+"))" if viewers else "c.source_type<>'live_session'")
        with self.connection.cursor() as cur:
            activated=camera_admissions(cur)
            if (slot and room_id==slot[0] and not activated) or (role=="view" and not viewer_access_enabled(room_id,activation=activated,slot_verified=True)):
                raise PermissionError("live playback unavailable")
            cur.execute(f"""SELECT g.account_id,g.expires_at FROM native_live_grant g
                JOIN native_live_room r ON r.room_id=g.room_id
                JOIN content_item c ON c.content_id=r.content_id
                JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                JOIN fluxhub_account viewer ON viewer.account_id=g.account_id AND viewer.account_status='active'
                WHERE g.room_id=%s AND g.purpose=%s AND g.token_sha256=%s
                AND g.revoked_at IS NULL AND g.expires_at>now()
                AND {room_eligibility(activation=activated)} AND ({ephemeral_view_sql}) AND ({ephemeral_session_sql})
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
