"""Default-off, one-owner, one-media-process room scheduler.

No takeover of a room with admitted media until the same edge confirms exit.
A prepared slot has never admitted media and may be replaced after its lease
expires. Reservations are durable and never refunded. These are application
limits, not a guarantee of host-wide bandwidth or a free Render contract.
"""
import os
import uuid
from datetime import timedelta, timezone

ROOM_BYTES = 416 * 1024 * 1024  # 96 ingest + 256 egress + 64 overhead reserve
FRESH_SECONDS = 30
MAX_MONTHLY_ROOMS = 20

def enabled():
    return os.getenv("MOBSTER_NATIVE_LIVE_ROTATION_ENABLED") == "true"

def limit():
    if not enabled():
        return None
    values = [os.getenv("MOBSTER_NATIVE_LIVE_ROTATION_MAX_SESSIONS_PER_MONTH",""),
              os.getenv("MOBSTER_NATIVE_LIVE_ROTATION_MONTHLY_BUDGET_BYTES","")]
    if any(not x.isascii() or not x.isdecimal() or len(x)>12 for x in values):
        return None
    count,budget = map(int,values)
    if not 1<=count<=MAX_MONTHLY_ROOMS or not ROOM_BYTES<=budget<=ROOM_BYTES*MAX_MONTHLY_ROOMS:
        return None
    return min(count,budget//ROOM_BYTES)

def admissions(cur):
    from .feature_activation import active
    return active(cur,"live")

def ready_predicate():
    return """EXISTS(SELECT 1 FROM mobster_live_rotation_slot slot WHERE singleton
        AND slot.room_id=r.room_id AND slot.ready_at IS NOT NULL AND slot.cleaned_at IS NULL
        AND slot.seen_at>now()-interval '30 seconds')"""

def month(now):
    dt=now.astimezone(timezone.utc)
    start=dt.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    end=(start+timedelta(days=32)).replace(day=1)
    return start.date(),end

def budget_available(cur,now):
    cap=limit()
    if cap is None:
        return False
    start,end=month(now)
    if now+timedelta(minutes=10)>=end:
        return False
    cur.execute("SELECT count(*) FROM mobster_live_rotation_reservation WHERE month_start=%s",(start,))
    return cur.fetchone()[0] < cap

def reserve(cur,room,now):
    from .native_live_control import LiveConflict
    if not budget_available(cur,now):
        raise LiveConflict("monthly live reservation exhausted")
    cur.execute("""INSERT INTO mobster_live_rotation_reservation(room_id,month_start,reserved_bytes)
        VALUES(%s,%s,%s)""",(room,month(now)[0],ROOM_BYTES))

def slot(cur, *, lock=False):
    cur.execute("""SELECT s.room_id,s.edge_id,s.ready_at,s.seen_at,r.room_state,
                          q.acknowledged_at, now(), EXISTS(SELECT 1 FROM mobster_live_rotation_reservation x WHERE x.room_id=s.room_id), s.cleaned_at
        FROM mobster_live_rotation_slot s LEFT JOIN native_live_room r ON r.room_id=s.room_id
        LEFT JOIN mobster_live_edge_cleanup q ON q.room_id=s.room_id WHERE s.singleton"""
        + (" FOR UPDATE OF s" if lock else ""))
    return cur.fetchone()

def prepared(cur, *, lock=False, allow_existing=False):
    row=slot(cur,lock=lock)
    if row is None or not row[0] or row[2] is None or row[3] is None or row[3]<=row[6]-timedelta(seconds=FRESH_SECONDS) or row[8] is not None:
        return None
    if row[4] is None and not row[7] and budget_available(cur,row[6]):
        return str(row[0])
    if allow_existing and row[4] in ("scheduled","broadcasting"):
        return str(row[0])
    return None

def edge_slot(cur,payload):
    """Trusted edge claim/poll/readiness; no access token or public id input."""
    from .native_live_control import identifier, LiveConflict, LiveNotFound, ephemeral_owner
    if not isinstance(payload,dict) or set(payload) not in ({"edgeId"},{"edgeId","readyRoomId"},{"edgeId","releasePreparedRoomId"}):
        raise ValueError("invalid live slot request")
    edge=identifier(payload["edgeId"])
    ready=identifier(payload["readyRoomId"]) if "readyRoomId" in payload else None
    release=identifier(payload["releasePreparedRoomId"]) if "releasePreparedRoomId" in payload else None
    row=slot(cur,lock=True)
    if row is None:
        raise LiveNotFound("live slot unavailable")
    current,claimed,ready_at,seen,state,ack,now,was_admitted,cleaned_at=row
    if release is not None:
        if str(current)!=release or str(claimed)!=edge or state is not None or was_admitted:
            raise LiveConflict("only unadmitted slot can be released")
        cur.execute("""UPDATE mobster_live_rotation_slot SET room_id=NULL,edge_id=NULL,
            ready_at=NULL,seen_at=NULL,prepared_at=NULL,cleaned_at=NULL WHERE singleton""")
        return {"roomId":None,"state":"idle","ready":False}
    if current is not None and state is None and was_admitted and cleaned_at is None:
        raise LiveConflict("prior admitted room metadata unavailable; cleanup proof required")
    def can_prepare():
        return enabled() and ephemeral_owner() is not None and admissions(cur) and budget_available(cur,now)
    # Prepared but unadmitted room can be discarded safely on a stale lease.
    # Admitted room requires verified cleanup acknowledgement, never takeover.
    replace=(current is None or (state in ("ended","cancelled") and ack is not None)
             or (state is None and was_admitted and cleaned_at is not None)
             or (state is None and not was_admitted and seen<=now-timedelta(seconds=FRESH_SECONDS)))
    if replace:
        if ready is not None:
            raise LiveConflict("stale live slot readiness")
        if not can_prepare():
            return {"roomId":None,"state":"idle","ready":False}
        current=str(uuid.uuid4())
        cur.execute("""UPDATE mobster_live_rotation_slot SET room_id=%s,edge_id=%s,
            ready_at=NULL,seen_at=now(),prepared_at=now(),cleaned_at=NULL WHERE singleton""",(current,edge))
        return {"roomId":current,"state":"prepared","ready":False}
    if str(claimed)!=edge:
        raise LiveConflict("live slot held by another edge; cleanup proof required")
    current=str(current)
    if state is None and not was_admitted and not can_prepare():
        # Kill switch must stop an idle child too; no media was admitted.
        cur.execute("""UPDATE mobster_live_rotation_slot SET room_id=NULL,edge_id=NULL,
            ready_at=NULL,seen_at=NULL,prepared_at=NULL,cleaned_at=NULL WHERE singleton""")
        return {"roomId":None,"state":"idle","ready":False}
    if ready is not None:
        if ready!=current or state not in (None,"scheduled","broadcasting") or (state is None and not can_prepare()):
            raise LiveConflict("live slot readiness rejected")
        cur.execute("""UPDATE mobster_live_rotation_slot SET ready_at=COALESCE(ready_at,now()),seen_at=now()
            WHERE singleton AND room_id=%s AND edge_id=%s""",(current,edge))
        ready_at=now
    else:
        cur.execute("UPDATE mobster_live_rotation_slot SET seen_at=now() WHERE singleton AND edge_id=%s",(edge,))
    return {"roomId":current,"state":state or "prepared","ready":ready_at is not None}

def cleanup_scope(cur,room,edge):
    """A rotated cleanup acknowledgment is bound to the exact owning edge."""
    row=slot(cur,lock=True)
    return bool(row and str(row[0])==room and str(row[1])==edge)


def mark_cleaned(cur,room,edge):
    """Persist trusted terminal process exit through later room metadata purge."""
    cur.execute("""UPDATE mobster_live_rotation_slot SET cleaned_at=COALESCE(cleaned_at,now())
        WHERE singleton AND room_id=%s AND edge_id=%s""",(room,edge))
    if not cur.rowcount:
        from .native_live_control import LiveNotFound
        raise LiveNotFound("room not found")


def was_cleaned(cur,room,edge):
    row=slot(cur,lock=True)
    return bool(row and str(row[0])==room and str(row[1])==edge and row[8] is not None)
