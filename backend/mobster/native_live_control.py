"""Native room control plane. Does not receive or verify media bytes."""
import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone
from . import live_rotation as rotation


class LiveConflict(Exception):
    pass


class LiveNotFound(Exception):
    pass


_ELIGIBLE = """c.source_type = 'catalogue_asset' AND c.media_type = 'video'
 AND c.visibility = 'public' AND c.publication_state = 'published'
 AND c.rights_state = 'cleared' AND c.moderation_state = 'approved'
 AND c.safety_state = 'clean' AND c.availability_state = 'available'
 AND c.deleted_at IS NULL AND a.account_status = 'active'"""

_COLUMNS = """r.room_id, r.content_id, r.scheduled_start, r.scheduled_end,
 r.room_state, r.started_at, r.heartbeat_at, r.last_ingest_sequence,
 r.last_ingest_action, r.last_ingest_observed_at"""


def enabled():
    return os.environ.get("MOBSTER_NATIVE_LIVE_CONTROL_ENABLED", "").lower() == "true"


def owner_pilot_only():
    """Disable legacy/public catalogue creation and restrict media to the test slot."""
    return os.environ.get("MOBSTER_NATIVE_LIVE_OWNER_PILOT_ONLY") == "true"


def public_pilot_viewers():
    """An explicit public signed-in audience for the one authorized creator."""
    return (owner_pilot_only() and
            os.environ.get("MOBSTER_NATIVE_LIVE_PILOT_PUBLIC_VIEWERS") == "true")


def ephemeral_viewer_policy_ready():
    return public_pilot_viewers() or bool(ephemeral_viewers())


def ephemeral_viewer_allowed(viewer):
    if viewer is None:
        return False
    try:
        identifier(viewer)
    except (ValueError, TypeError):
        return False
    return public_pilot_viewers() or viewer in ephemeral_viewers()


def ephemeral_capacity():
    """Operator-attested zero-overage capacity; 20 distinct accounts is a hard pilot ceiling."""
    if os.environ.get("MOBSTER_NATIVE_EPHEMERAL_CAPACITY_VERIFIED") != "true":
        return None
    try:
        raw = os.environ.get("MOBSTER_NATIVE_EPHEMERAL_MAX_VIEWERS", "")
        if not raw.isascii() or not raw.isdecimal() or len(raw) > 2:
            return None
        value = int(raw)
        return value if 1 <= value <= 20 else None
    except (ValueError, TypeError):
        return None


def ephemeral_owner(owner=None):
    """Validate gated owner; no environment-only production activation."""
    flags = ("MOBSTER_NATIVE_EPHEMERAL_LIVE_ENABLED", "MOBSTER_NATIVE_LIVE_ENABLED",
             "MOBSTER_NATIVE_LIVE_CONTROL_ENABLED", "MOBSTER_NATIVE_LIVE_GRANTS_ENABLED",
             "MOBSTER_NATIVE_LIVE_PLAYBACK_ENABLED", "MOBSTER_NATIVE_CAMERA_PUBLISHER_ENABLED",
             "MOBSTER_LIVE_PUBLISHER_GUARD_ENABLED", "MOBSTER_LIVE_PUBLISHER_TLS_ENABLED",
             "MOBSTER_LIVE_HLS_EDGE_ENABLED")
    cap=ephemeral_capacity()
    if cap is None or any(os.environ.get(flag)!="true" for flag in flags):
        return None
    if rotation.enabled() and (not owner_pilot_only() or cap>2 or rotation.limit() is None or os.getenv("MOBSTER_NATIVE_CAMERA_WSS_ENABLED")!="true"):
        return None
    try:
        configured=identifier(os.environ.get("MOBSTER_NATIVE_EPHEMERAL_OWNER_ID"))
        if owner is not None and identifier(owner)!=configured:
            return None
        return configured
    except ValueError:
        return None


def ephemeral_camera_room(owner=None, *, room_id=None):
    """Fixed room or canonical rotating-room candidate. SQL verifies actual slot."""
    authorized_owner=ephemeral_owner(owner)
    if authorized_owner is None:
        return None
    try:
        if rotation.enabled():
            return identifier(room_id),authorized_owner
        room=identifier(os.environ.get("MOBSTER_NATIVE_CAMERA_ROOM_ID"))
        if any(os.environ.get(key)!=room for key in
               ("MOBSTER_LIVE_ROOM_ID","MOBSTER_NATIVE_LIVE_HLS_ROOM_ID")):
            return None
        return room,authorized_owner
    except (ValueError,TypeError):
        return None


def ephemeral_viewers():
    """Pilot viewers are explicitly allowlisted; never public before moderation rollout."""
    owner = ephemeral_owner()
    if owner is None or (not rotation.enabled() and ephemeral_camera_room() is None):
        return frozenset()
    try:
        viewers = [identifier(value.strip()) for value in
                   os.environ.get("MOBSTER_NATIVE_EPHEMERAL_VIEWER_IDS","").split(",") if value.strip()]
    except ValueError:
        return frozenset()
    if not 1 <= len(viewers) <= 20:
        return frozenset()
    return frozenset([owner, *viewers])


def camera_admissions(cur):
    return ephemeral_owner() is not None and rotation.admissions(cur)


def room_eligibility(*, viewer=None, viewer_scoped=False, activation=False):
    """Existing asset eligibility plus tightly scoped private camera-session metadata.
    Values interpolated here are validated canonical UUIDs only, not raw request values.
    """
    slot = ephemeral_camera_room()
    owner = ephemeral_owner()
    rotating = rotation.enabled() and owner is not None
    if not activation or (not rotating and slot is None) or (viewer_scoped and not ephemeral_viewer_allowed(viewer)):
        return "FALSE" if owner_pilot_only() else _ELIGIBLE
    room_constraint = rotation.ready_predicate() if rotating else f"r.room_id = '{slot[0]}'::uuid"
    viewer_constraint = ""
    if viewer_scoped:
        # At this point the canonical UUID has passed the operator audience gate.
        viewer_constraint = f" AND mobster_live_allowed(r.room_id, '{identifier(viewer)}'::uuid)"
    private = f"""(
      {room_constraint} AND c.creator_account_id = '{owner}'::uuid
      AND c.source_type='live_session' AND c.media_type='video'
      AND r.startup_deadline IS NOT NULL
      AND c.visibility='private' AND c.publication_state='draft'
      AND c.rights_state='pending' AND c.moderation_state='pending'
      AND c.safety_state='pending' AND c.availability_state='unavailable'
      AND c.deleted_at IS NULL AND a.account_status='active'{viewer_constraint})"""
    return private if owner_pilot_only() else f"(({_ELIGIBLE}) OR {private})"


def authorized_ingest(header):
    """Separate server credential, never an account bearer or embedded app secret."""
    secret = os.environ.get("MOBSTER_NATIVE_LIVE_INGEST_TOKEN", "")
    return (32 <= len(secret) <= 256 and 32 <= len(header) <= 256
            and hmac.compare_digest(header.encode("utf-8"), secret.encode("utf-8")))


def identifier(value):
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError("invalid UUID")
    parsed = str(uuid.UUID(value))
    if parsed != value:
        raise ValueError("UUID must be canonical")
    return parsed


def instant(value):
    if not isinstance(value, str) or not 20 <= len(value) <= 40:
        raise ValueError("invalid timestamp")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("invalid timestamp") from None
    if result.tzinfo is None:
        raise ValueError("timestamp requires a timezone")
    return result.astimezone(timezone.utc)


def exact_keys(payload, fields):
    if not isinstance(payload, dict) or set(payload) != set(fields):
        raise ValueError("invalid live request fields")


def transition(state, action):
    """No terminal-state revival, no creator-authorized start or heartbeat."""
    allowed = {
        ("scheduled", "cancel"): "cancelled",
        ("scheduled", "start"): "broadcasting",
        ("broadcasting", "heartbeat"): "broadcasting",
        ("broadcasting", "end"): "ended",
    }
    if (state, action) not in allowed:
        raise LiveConflict("invalid room transition")
    return allowed[state, action]


def response(row):
    def iso(value):
        return value.isoformat() if value is not None else None
    return {"roomId": str(row[0]), "contentId": str(row[1]),
            "scheduledStart": iso(row[2]), "scheduledEnd": iso(row[3]),
            "roomState": row[4], "startedAt": iso(row[5]), "heartbeatAt": iso(row[6]),
            "playbackPolicy": "unavailable"}


class LiveRoomControl:
    """Caller owns transactions. Account lock serializes schedules; room lock serializes events."""
    def __init__(self, connection):
        self.connection = connection

    def dashboard(self, owner):
        """Bounded owner-only management view, including rooms no longer public."""
        owner = identifier(owner)
        slot = ephemeral_camera_room(owner)
        rotating = rotation.enabled() and ephemeral_owner(owner) is not None
        pilot = owner_pilot_only()
        with self.connection.cursor() as cur:
            cur.execute("SELECT account_id FROM fluxhub_account WHERE account_id=%s AND account_status='active'", (owner,))
            if not cur.fetchone():
                raise PermissionError("active account required")
            active = (slot is not None or rotating) and camera_admissions(cur)
            if pilot and slot is None and not rotating:
                return {"rooms": [], "eligibleVideos": [], "roomsTruncated": False,
                        "videosTruncated": False, "cameraCreationAvailable": False}
            room_filter = ("AND c.source_type='live_session'" if rotating else
                           "AND r.room_id=%s AND c.source_type='live_session'" if pilot else "")
            room_params = (owner, slot[0]) if pilot and not rotating else (owner,)
            cur.execute(f"""SELECT {_COLUMNS}, c.title, c.source_type
                FROM native_live_room r JOIN content_item c ON c.content_id=r.content_id
                WHERE c.creator_account_id=%s {room_filter}
                ORDER BY (r.room_state IN ('scheduled','broadcasting') AND r.scheduled_end>now()) DESC,
                         r.created_at DESC, r.room_id DESC LIMIT 101""", room_params)
            rooms = cur.fetchall()
            assets = []
            if not pilot:
                cur.execute(f"""SELECT c.content_id,c.title FROM content_item c
                    JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                    WHERE c.creator_account_id=%s AND {_ELIGIBLE}
                      AND NOT EXISTS (SELECT 1 FROM native_live_room r WHERE r.content_id=c.content_id
                          AND r.room_state IN ('scheduled','broadcasting') AND r.scheduled_end>now())
                    ORDER BY c.published_at DESC,c.content_id DESC LIMIT 101""", (owner,))
                assets = cur.fetchall()
            camera_creation_available = False
            if rotating and active and ephemeral_viewer_policy_ready():
                camera_creation_available = rotation.prepared(cur) is not None
            elif slot is not None and active and ephemeral_viewer_policy_ready():
                # A room ID is single-use; a new authorized room can be provisioned
                # even when this creator has old terminal session tombstones.
                cur.execute("SELECT 1 FROM native_live_room WHERE room_id=%s", (slot[0],))
                camera_creation_available = cur.fetchone() is None
        return {"rooms": [dict(response(row[:10]), title=row[10], ephemeral=row[11]=="live_session") for row in rooms[:100]
                          if row[11]!="live_session" or row[4] in ("scheduled","broadcasting")],
                "eligibleVideos": [{"contentId": str(row[0]), "title": row[1]} for row in assets[:100]],
                "roomsTruncated": len(rooms)>100, "videosTruncated": len(assets)>100,
                "cameraCreationAvailable": camera_creation_available}

    def create_ephemeral(self, owner, payload):
        if not isinstance(payload, dict) or set(payload) not in (
                {"mode", "title", "rightsConfirmed"}, {"mode", "title", "rightsConfirmed", "audience"}):
            raise ValueError("invalid live request fields")
        audience = payload.get("audience", "signed_in")
        if audience not in ("signed_in", "followers"):
            raise ValueError("invalid live audience")
        if payload["mode"] != "ephemeral_camera" or payload["rightsConfirmed"] is not True:
            raise ValueError("camera broadcast permission required")
        title = payload["title"]
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 300 or any(ord(ch) < 32 for ch in title):
            raise ValueError("invalid live title")
        title = title.strip()
        slot = ephemeral_camera_room(owner)
        rotating = rotation.enabled() and ephemeral_owner(owner) is not None
        if (slot is None and not rotating) or not ephemeral_viewer_policy_ready():
            raise LiveNotFound("camera publishing unavailable")
        owner = ephemeral_owner(owner) if rotating else slot[1]
        with self.connection.cursor() as cur:
            if not rotation.admissions(cur):
                raise LiveNotFound("camera publishing unavailable")
            cur.execute("SELECT account_id,now() FROM fluxhub_account WHERE account_id=%s AND account_status='active' FOR UPDATE", (owner,))
            account = cur.fetchone()
            if not account:
                raise LiveNotFound("active account required")
            now = account[1]
            room_id=rotation.prepared(cur,lock=True,allow_existing=True) if rotating else slot[0]
            if room_id is None:
                raise LiveConflict("live server preparing or capacity exhausted")
            cur.execute(f"""SELECT {_COLUMNS},c.title,r.audience FROM native_live_room r
                JOIN content_item c ON c.content_id=r.content_id
                WHERE r.room_id=%s AND c.creator_account_id=%s AND c.source_type='live_session'
                FOR UPDATE OF r""", (room_id, owner))
            previous = cur.fetchone()
            if previous:
                if previous[4] not in ("scheduled", "broadcasting") or previous[3] <= now:
                    raise LiveConflict("camera session has ended")
                if previous[10] != title or previous[11] != audience:
                    raise LiveConflict("camera session already exists")
                return dict(response(previous), title=title, ephemeral=True, audience=previous[11])
            cur.execute("""SELECT 1 FROM native_live_room r JOIN content_item c USING(content_id)
                WHERE c.creator_account_id=%s AND c.source_type='live_session'
                  AND r.room_state IN ('scheduled','broadcasting') AND r.scheduled_end>now()
                LIMIT 1""",(owner,))
            if cur.fetchone():
                raise LiveConflict("another camera session is still active")
            content_id = str(uuid.uuid4())
            end = now + timedelta(minutes=10)
            # Never create an asset, upload, storage location, or published catalogue row.
            cur.execute("""INSERT INTO content_item(content_id,creator_account_id,source_type,media_type,title)
                            VALUES (%s,%s,'live_session','video',%s)""", (content_id,owner,title))
            invite_only = not public_pilot_viewers()
            cur.execute("""INSERT INTO native_live_room(room_id,content_id,scheduled_start,scheduled_end,
                            audience,startup_deadline,invite_only)
                            VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                        (room_id,content_id,now,end,audience,now+timedelta(minutes=2),invite_only))
            if rotating:
                rotation.reserve(cur,room_id,now)
            if invite_only:
                invitations = sorted(ephemeral_viewers())
                cur.execute("""INSERT INTO mobster_live_invite(room_id,account_id)
                    SELECT %s,account_id FROM fluxhub_account WHERE account_id=ANY(%s::uuid[])
                      AND account_status='active' ON CONFLICT DO NOTHING""", (room_id,invitations))
            return dict(response((room_id,content_id,now,end,"scheduled",None,None,0,None,None)),
                        title=title,ephemeral=True,audience=audience)

    def schedule(self, owner, payload):
        if isinstance(payload, dict) and payload.get("mode") == "ephemeral_camera":
            return self.create_ephemeral(owner, payload)
        if owner_pilot_only():
            raise LiveNotFound("catalogue live scheduling unavailable during camera pilot")
        exact_keys(payload, ("roomId", "contentId", "scheduledStart", "scheduledEnd"))
        room_id, content_id = identifier(payload["roomId"]), identifier(payload["contentId"])
        start, end = instant(payload["scheduledStart"]), instant(payload["scheduledEnd"])
        if not timedelta(0) < end - start <= timedelta(hours=24):
            raise ValueError("room duration must be positive and at most 24 hours")
        with self.connection.cursor() as cur:
            cur.execute("SELECT account_id FROM fluxhub_account WHERE account_id=%s AND account_status='active' FOR UPDATE", (owner,))
            if not cur.fetchone():
                raise LiveNotFound("room or eligible content not found")
            cur.execute(f"""SELECT {_COLUMNS} FROM native_live_room r JOIN content_item c ON c.content_id=r.content_id
                            WHERE r.room_id=%s AND c.creator_account_id=%s""", (room_id, owner))
            previous = cur.fetchone()
            if previous:
                if str(previous[1]) != content_id or previous[2] != start or previous[3] != end:
                    raise LiveConflict("room identifier already used")
                return response(previous)
            cur.execute(f"""SELECT c.content_id, now() FROM content_item c
                             JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                             WHERE c.content_id=%s AND c.creator_account_id=%s AND {_ELIGIBLE}
                             FOR UPDATE OF c""", (content_id, owner))
            eligible = cur.fetchone()
            if not eligible:
                raise LiveNotFound("room or eligible content not found")
            now = eligible[1]
            if not now < start <= now + timedelta(days=7):
                raise ValueError("scheduled start must be within the next seven days")
            # Expired rooms are terminalized before checking the open-room budget.
            cur.execute("""UPDATE native_live_room r SET room_state=CASE WHEN r.room_state='scheduled'
                              THEN 'cancelled' ELSE 'ended' END
                           FROM content_item c WHERE c.content_id=r.content_id AND c.creator_account_id=%s
                             AND r.room_state IN ('scheduled','broadcasting') AND r.scheduled_end<=now()""", (owner,))
            cur.execute("""SELECT count(*) FROM native_live_room r JOIN content_item c ON c.content_id=r.content_id
                            WHERE c.creator_account_id=%s AND r.room_state IN ('scheduled','broadcasting')""", (owner,))
            if cur.fetchone()[0] >= 20:
                raise LiveConflict("open room limit reached")
            cur.execute("""INSERT INTO native_live_room(room_id,content_id,scheduled_start,scheduled_end)
                           VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING room_id""",
                        (room_id, content_id, start, end))
            if not cur.fetchone():
                raise LiveConflict("room identifier or content already has an open room")
            return response((room_id, content_id, start, end, "scheduled", None, None, 0, None, None))

    def owner_action(self, owner, room_id, action):
        room_id = identifier(room_id)
        pilot=owner_pilot_only()
        if pilot:
            try:
                configured_owner=identifier(os.getenv("MOBSTER_NATIVE_EPHEMERAL_OWNER_ID"))
            except (TypeError,ValueError):
                raise LiveNotFound("room not found") from None
            if owner != configured_owner:
                raise LiveNotFound("room not found")
        if action not in {"cancel", "end", "finish"}:
            raise ValueError("unsupported owner action")
        with self.connection.cursor() as cur:
            cur.execute(f"""SELECT {_COLUMNS} FROM native_live_room r
                            JOIN content_item c ON c.content_id=r.content_id
                            WHERE r.room_id=%s AND c.creator_account_id=%s
                            {"AND c.source_type='live_session'" if pilot else ""} FOR UPDATE OF r""", (room_id, owner))
            row = cur.fetchone()
            if not row:
                raise LiveNotFound("room not found")
            if action == "finish":
                cur.execute("SELECT source_type FROM content_item WHERE content_id=%s", (row[1],))
                if cur.fetchone() != ("live_session",):
                    raise LiveNotFound("ephemeral session not found")
                if row[4] in ("cancelled", "ended"):
                    return response(row)
                action = "cancel" if row[4] == "scheduled" else "end"
            target = "cancelled" if action == "cancel" else "ended"
            if row[4] == target:
                return response(row)
            target = transition(row[4], action)
            cur.execute("UPDATE native_live_room SET room_state=%s WHERE room_id=%s", (target, room_id))
            return response((*row[:4], target, *row[5:]))

    def edge_cleanup(self, room_id, payload):
        """Terminal cleanup poll/ack. Independent of admission flags."""
        room_id = identifier(room_id)
        # Static acknowledgements use the original fixed-room contract.
        # Rotating acknowledgements always require the exact owning edge ID,
        # even if admission or rotation flags were subsequently disabled.
        dynamic=isinstance(payload,dict) and "edgeId" in payload
        if dynamic:
            if set(payload) not in ({"edgeId"},{"edgeId","acknowledge"}) or ("acknowledge" in payload and payload["acknowledge"] is not True):
                raise ValueError("invalid cleanup request")
            edge=identifier(payload["edgeId"])
            acknowledge=payload.get("acknowledge") is True
        else:
            if room_id != os.environ.get("MOBSTER_LIVE_ROOM_ID"):
                raise LiveNotFound("room not found")
            if payload not in ({}, {"acknowledge": True}) or (payload and payload.get("acknowledge") is not True):
                raise ValueError("invalid cleanup request")
            acknowledge=bool(payload)
        with self.connection.cursor() as cur:
            if dynamic and not rotation.cleanup_scope(cur,room_id,edge):
                raise LiveNotFound("room not found")
            cur.execute("""SELECT r.room_state, q.requested_at, q.acknowledged_at
                FROM native_live_room r JOIN content_item c USING(content_id)
                LEFT JOIN mobster_live_edge_cleanup q USING(room_id)
                WHERE r.room_id=%s AND c.source_type='live_session' FOR UPDATE OF r""", (room_id,))
            row = cur.fetchone()
            if row is None:
                if dynamic and rotation.was_cleaned(cur,room_id,edge):
                    return {"roomId":room_id,"cleanupRequired":True,"acknowledged":True}
                raise LiveNotFound("room not found")
            terminal = row[0] in ("ended", "cancelled") and row[1] is not None
            acknowledged = row[2] is not None
            if acknowledge:
                if not terminal:
                    raise LiveConflict("room is not terminal")
                cur.execute("""UPDATE mobster_live_edge_cleanup SET acknowledged_at=COALESCE(acknowledged_at,now())
                    WHERE room_id=%s""", (room_id,))
                if dynamic:
                    rotation.mark_cleaned(cur,room_id,edge)
                acknowledged = True
            return {"roomId": room_id, "cleanupRequired": terminal, "acknowledged": acknowledged}

    def ingest(self, room_id, payload):
        room_id = identifier(room_id)
        exact_keys(payload, ("action", "sequence", "observedAt"))
        action, sequence = payload["action"], payload["sequence"]
        if action not in ("start", "heartbeat", "end") or type(sequence) is not int or not 1 <= sequence <= 2**63-1:
            raise ValueError("invalid ingest event")
        observed = instant(payload["observedAt"])
        with self.connection.cursor() as cur:
            activated=camera_admissions(cur)
            cur.execute(f"""SELECT {_COLUMNS}, ({room_eligibility(activation=activated)}), now(),r.startup_deadline,c.source_type
                            FROM native_live_room r JOIN content_item c ON c.content_id=r.content_id
                            JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                            WHERE r.room_id=%s FOR UPDATE OF r""", (room_id,))
            row = cur.fetchone()
            if not row:
                raise LiveNotFound("room not found")
            if sequence == row[7]:
                if action == row[8] and observed == row[9]:
                    return response(row)  # Exact retry never renews heartbeat.
                raise LiveConflict("ingest sequence already used")
            if sequence < row[7] or (row[9] is not None and observed < row[9]):
                raise LiveConflict("out-of-order ingest event")
            now = row[11]
            if not now - timedelta(seconds=30) <= observed <= now:
                raise ValueError("ingest observation must be within the last 30 seconds")
            target = transition(row[4], action)
            if action != "end":
                if row[13]=="live_session" and not activated:
                    raise LiveConflict("camera publishing unavailable")
                if not row[10]:
                    raise LiveConflict("content is no longer eligible")
                if not row[2] <= observed < row[3] or now >= row[3]:
                    raise LiveConflict("room is outside its broadcast window")
                if row[13] == "live_session":
                    if action == "start" and (row[12] is None or now >= row[12]):
                        raise LiveConflict("camera startup deadline elapsed")
                    if action == "heartbeat" and (row[6] is None or row[6] <= now-timedelta(seconds=30)):
                        raise LiveConflict("camera heartbeat expired; cannot revive room")
            started = observed if action == "start" else row[5]
            heartbeat = observed if action in ("start", "heartbeat") else row[6]
            cur.execute("""UPDATE native_live_room SET room_state=%s, started_at=%s, heartbeat_at=%s,
                           last_ingest_sequence=%s, last_ingest_action=%s, last_ingest_observed_at=%s WHERE room_id=%s""",
                        (target, started, heartbeat, sequence, action, observed, room_id))
            return response((*row[:4], target, started, heartbeat, sequence, action, observed))


def cleanup_ephemeral(connection):
    """Bounded server-side reaper; expiry still denies access if this worker is offline."""
    with connection.cursor() as cur:
        cur.execute("""WITH expired AS (
            SELECT r.room_id FROM native_live_room r JOIN content_item c ON c.content_id=r.content_id
            WHERE c.source_type='live_session' AND r.room_state IN ('scheduled','broadcasting')
              AND (r.scheduled_end<=now() OR
                   (r.room_state='scheduled' AND
                    COALESCE(r.startup_deadline,r.scheduled_start+interval '2 minutes')<=now()) OR
                   (r.room_state='broadcasting' AND r.heartbeat_at<=now()-interval '30 seconds') OR
                   EXISTS(SELECT 1 FROM fluxhub_account a WHERE a.account_id=c.creator_account_id
                           AND a.account_status<>'active'))
            ORDER BY r.scheduled_end LIMIT 100 FOR UPDATE OF r SKIP LOCKED)
            UPDATE native_live_room r SET room_state=CASE WHEN r.room_state='scheduled'
                      THEN 'cancelled' ELSE 'ended' END
            FROM expired e WHERE r.room_id=e.room_id""")
        return cur.rowcount
