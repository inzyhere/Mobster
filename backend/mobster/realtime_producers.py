"""Drain committed feature invalidations into the existing durable journal."""
from .realtime_events import enabled

BATCH_SIZE=256


def drain(connect):
    if not enabled():
        return 0
    db=connect()
    try:
        with db.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='5000ms'")
            # A single bounded drainer across gateway replicas. This is a
            # transaction lock, safe through transaction-pooled connections.
            cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended('mobster:realtime:drain',0))")
            if not cur.fetchone()[0]:
                db.rollback()
                return 0
            cur.execute("""SELECT event_id,account_id,topic FROM mobster_realtime_pending
                ORDER BY event_id LIMIT %s FOR UPDATE SKIP LOCKED""",(BATCH_SIZE,))
            rows=cur.fetchall()
            if rows:
                # Coalesce invalidations only within the claimed batch. Any
                # concurrent producer has a distinct ID and is never deleted.
                for owner,topic in sorted({(str(row[1]),row[2]) for row in rows}):
                    cur.execute("SELECT mobster_realtime_emit(%s,%s)",(owner,topic))
                cur.execute("DELETE FROM mobster_realtime_pending WHERE event_id=ANY(%s)",
                            ([row[0] for row in rows],))
        db.commit()
        return len(rows)
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()
