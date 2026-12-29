"""Durable follower notices for verified, currently playable native rooms.

Pulse is transient scope state; no per-participant identity or expression is
copied into a persistent notification.
"""
from .native_live_control import room_eligibility,camera_admissions
from .native_live_grants import viewer_access_enabled

BATCH_SIZE=100


def drain_live_notices(connect):
    db=connect()
    try:
        with db.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='5000ms'")
            cur.execute("""SELECT room_id,admitted_at,after_account FROM mobster_live_notice_job
                WHERE completed_at IS NULL ORDER BY admitted_at,room_id LIMIT 1 FOR UPDATE SKIP LOCKED""")
            job=cur.fetchone()
            if not job:
                db.rollback()
                return 0
            room,admitted,after=job
            followers=[]
            activated=camera_admissions(cur)
            if viewer_access_enabled(str(room),activation=activated,cursor=cur):
                cur.execute("""SELECT c.creator_account_id FROM native_live_room r
                    JOIN content_item c ON c.content_id=r.content_id
                    JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                    WHERE r.room_id=%s AND r.room_state='broadcasting' AND r.started_at<=now()
                      AND r.scheduled_end>now() AND r.heartbeat_at BETWEEN now()-interval '90 seconds' AND now()
                      AND """+room_eligibility(activation=activated),(room,))
                row=cur.fetchone()
                if row:
                    actor=row[0]
                    cur.execute("""SELECT f.follower_account_id FROM account_follow f
                        WHERE f.followed_account_id=%s AND f.created_at<=%s
                          AND (%s::uuid IS NULL OR f.follower_account_id>%s::uuid)
                        ORDER BY f.follower_account_id LIMIT %s""",(actor,admitted,after,after,BATCH_SIZE))
                    followers=[r[0] for r in cur.fetchall()]
                    if followers:
                        cur.execute("""INSERT INTO mobster_notification(notification_id,recipient_id,actor_id,kind,room_id)
                            SELECT gen_random_uuid(),f.recipient,%s,'creator_live',%s
                            FROM unnest(%s::uuid[]) AS f(recipient)
                            WHERE mobster_live_notice_visible(%s,f.recipient,%s)
                            ORDER BY f.recipient ON CONFLICT DO NOTHING""",(actor,room,followers,room,actor))
            if len(followers)<BATCH_SIZE:
                cur.execute("UPDATE mobster_live_notice_job SET completed_at=clock_timestamp() WHERE room_id=%s",(room,))
            else:
                cur.execute("UPDATE mobster_live_notice_job SET after_account=%s WHERE room_id=%s",(followers[-1],room))
        db.commit()
        return 1
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()
