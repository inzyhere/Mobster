"""Bounded native room presence, without identity exposure or fake viewer counts."""
import os


def enabled():
    return os.getenv("MOBSTER_REALTIME_PRESENCE_ENABLED","false").lower()=="true"


def band(count):
    if count<5:
        return None
    for lower,upper in ((5,9),(10,19),(20,49),(50,99),(100,199),(200,499),
                        (500,999),(1000,1999),(2000,4999),(5000,9999)):
        if lower<=count<=upper:
            return {"minimum":lower,"maximum":upper}
    return {"minimum":10000,"maximum":None}


def refresh(db,owner,room,creator):
    """Caller already passed native room eligibility. Commit with snapshot."""
    with db.cursor() as cur:
        cur.execute("""INSERT INTO mobster_realtime_room_presence(room_id,account_id,expires_at)
            VALUES (%s,%s,clock_timestamp()+interval '35 seconds')
            ON CONFLICT(room_id,account_id) DO UPDATE SET expires_at=EXCLUDED.expires_at
            WHERE mobster_realtime_room_presence.expires_at<clock_timestamp()+interval '20 seconds'""",
            (room,owner))
        cur.execute("""SELECT count(*) FROM mobster_realtime_room_presence p
            JOIN fluxhub_account a ON a.account_id=p.account_id AND a.account_status='active'
            WHERE p.room_id=%s AND p.expires_at>clock_timestamp()
              AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
                (b.blocker_account_id=p.account_id AND b.blocked_account_id IN (%s,%s))
                OR (b.blocked_account_id=p.account_id AND b.blocker_account_id IN (%s,%s)))""",
            (room,owner,creator,owner,creator))
        count=int(cur.fetchone()[0])
    return {"kind":"connected_mobster_accounts","band":band(count)}


def cleanup(connect):
    if not enabled():
        return 0
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='3000ms'")
            cur.execute("""WITH expired AS (
                SELECT room_id,account_id FROM mobster_realtime_room_presence
                WHERE expires_at<=clock_timestamp() ORDER BY expires_at
                LIMIT 1000 FOR UPDATE SKIP LOCKED)
                DELETE FROM mobster_realtime_room_presence p USING expired e
                WHERE p.room_id=e.room_id AND p.account_id=e.account_id
                  AND p.expires_at<=clock_timestamp()""")
            return cur.rowcount
