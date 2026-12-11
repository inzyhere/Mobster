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
        with self.connection.cursor() as cur:
            cur.execute("SELECT account_id FROM fluxhub_account WHERE account_id=%s AND account_status='active'", (owner,))
            if not cur.fetchone():
                raise PermissionError("active account required")
            cur.execute(f"""SELECT {_COLUMNS}, c.title
                FROM native_live_room r JOIN content_item c ON c.content_id=r.content_id
                WHERE c.creator_account_id=%s
                ORDER BY (r.room_state IN ('scheduled','broadcasting') AND r.scheduled_end>now()) DESC,
                         r.created_at DESC, r.room_id DESC LIMIT 101""", (owner,))
            rooms = cur.fetchall()
            cur.execute(f"""SELECT c.content_id,c.title FROM content_item c
                JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                WHERE c.creator_account_id=%s AND {_ELIGIBLE}
                  AND NOT EXISTS (SELECT 1 FROM native_live_room r WHERE r.content_id=c.content_id
                      AND r.room_state IN ('scheduled','broadcasting') AND r.scheduled_end>now())
                ORDER BY c.published_at DESC,c.content_id DESC LIMIT 101""", (owner,))
            assets = cur.fetchall()
        return {"rooms": [dict(response(row[:10]), title=row[10]) for row in rooms[:100]],
                "eligibleVideos": [{"contentId": str(row[0]), "title": row[1]} for row in assets[:100]],
                "roomsTruncated": len(rooms)>100, "videosTruncated": len(assets)>100}

    def schedule(self, owner, payload):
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
        if action not in {"cancel", "end"}:
            raise ValueError("unsupported owner action")
        with self.connection.cursor() as cur:
            cur.execute(f"""SELECT {_COLUMNS} FROM native_live_room r
                            JOIN content_item c ON c.content_id=r.content_id
                            WHERE r.room_id=%s AND c.creator_account_id=%s FOR UPDATE OF r""", (room_id, owner))
            row = cur.fetchone()
            if not row:
                raise LiveNotFound("room not found")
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
            cur.execute(f"""SELECT {_COLUMNS}, ({_ELIGIBLE}), now()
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
