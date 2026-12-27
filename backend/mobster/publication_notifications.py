"""Bounded durable follower publication fan-out. No network I/O."""
from .realtime_followers import PUBLIC_CONTENT

BATCH_SIZE=100


def drain_publication_notices(connect):
    db=connect()
    try:
        with db.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='5000ms'")
            cur.execute("""SELECT content_id,admitted_at,after_account FROM mobster_publication_notice_job
                WHERE completed_at IS NULL AND (admitted_at<=clock_timestamp()-interval '2 minutes'
                    OR EXISTS (SELECT 1 FROM content_item c WHERE c.content_id=mobster_publication_notice_job.content_id AND c.source_type='social_post'))
                ORDER BY admitted_at,content_id LIMIT 1 FOR UPDATE SKIP LOCKED""")
            job=cur.fetchone()
            if not job:
                db.rollback()
                return 0
            content,admitted,after=job
            cur.execute("""SELECT c.creator_account_id FROM content_item c
                JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                LEFT JOIN social_post sp ON sp.post_id=c.content_id
                WHERE c.content_id=%s AND (c.source_type<>'catalogue_asset' OR (c.media_type IN ('video','audio','image')
        AND NOT EXISTS (SELECT 1 FROM social_post attached
            WHERE attached.creator_account_id=c.creator_account_id AND (attached.attachment_content_id=c.content_id OR attached.extra_image_ids @> ARRAY[c.content_id])))) AND """+PUBLIC_CONTENT,(content,))
            row=cur.fetchone()
            followers=[]
            if row:
                actor=row[0]
                cur.execute("""SELECT f.follower_account_id FROM account_follow f
                    WHERE f.followed_account_id=%s AND f.created_at<=%s
                      AND (%s::uuid IS NULL OR f.follower_account_id>%s::uuid)
                    ORDER BY f.follower_account_id LIMIT %s""",(actor,admitted,after,after,BATCH_SIZE))
                followers=[r[0] for r in cur.fetchall()]
                if followers:
                    # Shared eligibility function is checked again at insert and
                    # on every inbox/dispatch read. Sorted pages bound lock fan-out.
                    cur.execute("""INSERT INTO mobster_notification(notification_id,recipient_id,actor_id,kind,post_id)
                        SELECT gen_random_uuid(),f.recipient,%s,'creator_publication',%s
                        FROM unnest(%s::uuid[]) AS f(recipient)
                        WHERE mobster_publication_notice_visible(%s,f.recipient,%s)
                        ORDER BY f.recipient ON CONFLICT DO NOTHING""",(actor,content,followers,content,actor))
            if len(followers)<BATCH_SIZE:
                cur.execute("""UPDATE mobster_publication_notice_job SET completed_at=clock_timestamp()
                    WHERE content_id=%s""",(content,))
            else:
                cur.execute("UPDATE mobster_publication_notice_job SET after_account=%s WHERE content_id=%s",
                    (followers[-1],content))
        db.commit()
        return 1
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()
