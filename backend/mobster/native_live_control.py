"""Native room control plane. Does not receive or verify media bytes."""
import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone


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


def ephemeral_camera_room(owner=None):
    """Single authorized, nonproduction rehearsal slot; never infer host readiness."""
    flags = ("MOBSTER_NATIVE_EPHEMERAL_LIVE_ENABLED", "MOBSTER_NATIVE_LIVE_ENABLED",
             "MOBSTER_NATIVE_LIVE_CONTROL_ENABLED", "MOBSTER_NATIVE_LIVE_GRANTS_ENABLED",
             "MOBSTER_NATIVE_LIVE_PLAYBACK_ENABLED", "MOBSTER_NATIVE_CAMERA_PUBLISHER_ENABLED",
             "MOBSTER_LIVE_PUBLISHER_GUARD_ENABLED", "MOBSTER_LIVE_PUBLISHER_TLS_ENABLED",
             "MOBSTER_LIVE_HLS_EDGE_ENABLED")
    if any(os.environ.get(flag) != "true" for flag in flags):
        return None
    try:
        authorized_owner = identifier(os.environ.get("MOBSTER_NATIVE_EPHEMERAL_OWNER_ID"))
        room = identifier(os.environ.get("MOBSTER_NATIVE_CAMERA_ROOM_ID"))
        if owner is not None and identifier(owner) != authorized_owner:
            return None
        if any(os.environ.get(key) != room for key in
               ("MOBSTER_LIVE_ROOM_ID", "MOBSTER_NATIVE_LIVE_HLS_ROOM_ID")):
            return None
        return room, authorized_owner
    except (ValueError, TypeError):
        return None


def ephemeral_viewers():
    """Pilot viewers are explicitly allowlisted; never public before moderation rollout."""
    slot = ephemeral_camera_room()
    if slot is None:
        return frozenset()
    try:
        viewers = [identifier(value.strip()) for value in
                   os.environ.get("MOBSTER_NATIVE_EPHEMERAL_VIEWER_IDS","").split(",") if value.strip()]
    except ValueError:
        return frozenset()
    if not 1 <= len(viewers) <= 20:
        return frozenset()
    return frozenset([slot[1], *viewers])


def room_eligibility(*, viewer=None, viewer_scoped=False):
    """Existing asset eligibility plus tightly scoped private camera-session metadata.
    Values interpolated here are canonical UUIDs from validated operator config, never requests.
    """
    slot = ephemeral_camera_room()
    if slot is None or (viewer_scoped and not ephemeral_viewer_allowed(viewer)):
        return "FALSE" if owner_pilot_only() else _ELIGIBLE
    room, owner = slot
    private = f"""(
      r.room_id = '{room}'::uuid AND c.creator_account_id = '{owner}'::uuid
      AND c.source_type='live_session' AND c.media_type='video'
      AND c.visibility='private' AND c.publication_state='draft'
      AND c.rights_state='pending' AND c.moderation_state='pending'
      AND c.safety_state='pending' AND c.availability_state='unavailable'
      AND c.deleted_at IS NULL AND a.account_status='active')"""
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
        pilot = owner_pilot_only()
        with self.connection.cursor() as cur:
            cur.execute("SELECT account_id FROM fluxhub_account WHERE account_id=%s AND account_status='active'", (owner,))
            if not cur.fetchone():
                raise PermissionError("active account required")
            if pilot and slot is None:
                return {"rooms": [], "eligibleVideos": [], "roomsTruncated": False,
                        "videosTruncated": False, "cameraCreationAvailable": False}
            room_filter = "AND r.room_id=%s AND c.source_type='live_session'" if pilot else ""
            room_params = (owner, slot[0]) if pilot else (owner,)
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
            if slot is not None and ephemeral_viewer_policy_ready():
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
        exact_keys(payload, ("mode", "title", "rightsConfirmed"))
        if payload["mode"] != "ephemeral_camera" or payload["rightsConfirmed"] is not True:
            raise ValueError("camera broadcast permission required")
        title = payload["title"]
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 300 or any(ord(ch) < 32 for ch in title):
            raise ValueError("invalid live title")
        title = title.strip()
        slot = ephemeral_camera_room(owner)
        if slot is None or not ephemeral_viewer_policy_ready():
            raise LiveNotFound("camera publishing unavailable")
        room_id, owner = slot
        with self.connection.cursor() as cur:
            cur.execute("SELECT account_id,now() FROM fluxhub_account WHERE account_id=%s AND account_status='active' FOR UPDATE", (owner,))
            account = cur.fetchone()
            if not account:
                raise LiveNotFound("active account required")
            now = account[1]
            cur.execute(f"""SELECT {_COLUMNS},c.title FROM native_live_room r
                JOIN content_item c ON c.content_id=r.content_id
                WHERE r.room_id=%s AND c.creator_account_id=%s AND c.source_type='live_session'
                FOR UPDATE OF r""", (room_id, owner))
            previous = cur.fetchone()
            if previous:
                if previous[4] not in ("scheduled", "broadcasting") or previous[3] <= now:
                    raise LiveConflict("camera session has ended")
                if previous[10] != title:
                    raise LiveConflict("camera session already exists")
                return dict(response(previous), title=title, ephemeral=True)
            content_id = str(uuid.uuid4())
            end = now + timedelta(minutes=10)
            # Never create an asset, upload, storage location, or published catalogue row.
            cur.execute("""INSERT INTO content_item(content_id,creator_account_id,source_type,media_type,title)
                            VALUES (%s,%s,'live_session','video',%s)""", (content_id,owner,title))
            cur.execute("""INSERT INTO native_live_room(room_id,content_id,scheduled_start,scheduled_end)
                            VALUES (%s,%s,%s,%s)""", (room_id,content_id,now,end))
            return dict(response((room_id,content_id,now,end,"scheduled",None,None,0,None,None)),
                        title=title,ephemeral=True)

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
        if owner_pilot_only():
            slot = ephemeral_camera_room(owner)
            if slot is None or room_id != slot[0]:
                raise LiveNotFound("room not found")
        if action not in {"cancel", "end", "finish"}:
            raise ValueError("unsupported owner action")
        with self.connection.cursor() as cur:
            cur.execute(f"""SELECT {_COLUMNS} FROM native_live_room r
                            JOIN content_item c ON c.content_id=r.content_id
                            WHERE r.room_id=%s AND c.creator_account_id=%s FOR UPDATE OF r""", (room_id, owner))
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

    def ingest(self, room_id, payload):
        room_id = identifier(room_id)
        exact_keys(payload, ("action", "sequence", "observedAt"))
        action, sequence = payload["action"], payload["sequence"]
        if action not in ("start", "heartbeat", "end") or type(sequence) is not int or not 1 <= sequence <= 2**63-1:
            raise ValueError("invalid ingest event")
        observed = instant(payload["observedAt"])
        with self.connection.cursor() as cur:
            cur.execute(f"""SELECT {_COLUMNS}, ({room_eligibility()}), now()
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
                if not row[10]:
                    raise LiveConflict("content is no longer eligible")
                if not row[2] <= observed < row[3] or now >= row[3]:
                    raise LiveConflict("room is outside its broadcast window")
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
                   (r.room_state='broadcasting' AND r.heartbeat_at<=now()-interval '90 seconds'))
            ORDER BY r.scheduled_end LIMIT 100 FOR UPDATE OF r SKIP LOCKED)
            UPDATE native_live_room r SET room_state=CASE WHEN r.room_state='scheduled'
                      THEN 'cancelled' ELSE 'ended' END
            FROM expired e WHERE r.room_id=e.room_id""")
        return cur.rowcount
