"""Durable, account-only invalidations. The authorized REST APIs remain authoritative."""
import os
import uuid

TOPICS=("notifications","library","relationships","profile","content","uploads","comments")
MAX_SEQUENCE=9223372036854775807


def enabled():
    return os.getenv("MOBSTER_REALTIME_ENABLED","false").strip().lower()=="true"


def account_uuid(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("invalid account") from None


def cursor_value(value):
    if type(value) is not str or not value.isascii() or not value.isdecimal() or len(value)>19:
        raise ValueError("invalid event cursor")
    cursor=int(value)
    if cursor>MAX_SEQUENCE:
        raise ValueError("invalid event cursor")
    return cursor


def emit(connection, account_id, topic):
    if topic not in TOPICS:
        raise ValueError("unknown realtime topic")
    if enabled():
        with connection.cursor() as cur:
            cur.execute("SELECT mobster_realtime_emit(%s,%s)",(account_uuid(account_id),topic))


def replay(connection, account_id, after=None, limit=64):
    owner=account_uuid(account_id)
    if type(limit) is not int or not 1<=limit<=64:
        raise ValueError("invalid replay limit")
    if after is not None:
        after=cursor_value(after)
    # One statement: head and rows share the same MVCC snapshot. No gap from
    # a concurrent producer advancing the head between two SELECT statements.
    with connection.cursor() as cur:
        cur.execute("""WITH head AS (
            SELECT COALESCE(h.sequence,0) AS sequence
            FROM fluxhub_account a LEFT JOIN mobster_realtime_account_head h ON h.account_id=a.account_id
            WHERE a.account_id=%s AND a.account_status='active'
        )
        SELECT head.sequence,e.sequence,e.topic FROM head
        LEFT JOIN LATERAL (
            SELECT sequence,topic FROM mobster_realtime_account_event
            WHERE account_id=%s AND %s::bigint IS NOT NULL AND sequence>%s::bigint
            ORDER BY sequence LIMIT %s
        ) e ON true ORDER BY e.sequence""",(owner,owner,after,after,limit))
        rows=cur.fetchall()
    if not rows:
        raise PermissionError("active account required")
    head=rows[0][0]
    # A missing initial cursor, retention gap, database restore or inconsistent
    # ledger requires a full authorized snapshot. Never silently skip changes.
    events=[(seq,topic) for _,seq,topic in rows if seq is not None]
    reset = after is None or after > head
    if not reset:
        reset = ((after < head and not events) or
                 any(seq != after+1+i or seq > head or topic not in TOPICS
                     for i,(seq,topic) in enumerate(events)))
    if reset:
        return {"version":1,"cursor":str(head),"reset":True,"topics":list(TOPICS),
                "events":[],"hasMore":False}
    end=events[-1][0] if events else after
    return {"version":1,"cursor":str(end),"reset":False,"topics":[],
            "events":[{"sequence":str(seq),"topic":topic} for seq,topic in events],
            "hasMore":end<head}
