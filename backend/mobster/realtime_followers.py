"""Bounded follower-feed invalidation; no inbox or push fan-out."""
from .realtime_events import enabled

BATCH_SIZE=100

# Do not distribute pending, private, blocked or ineligible publications.
# Actual feed reads additionally enforce ranking, hidden creators and delivery.
PUBLIC_CONTENT = """c.post_job IS NULL AND mobster_gallery_ready(sp.creator_account_id,sp.extra_image_ids)
    AND c.visibility='public' AND c.publication_state='published'
    AND c.moderation_state='approved' AND c.availability_state='available'
    AND c.safety_state IN ('clean','unscanned') AND c.deleted_at IS NULL
    AND a.account_status='active'
    AND ((c.source_type='catalogue_asset' AND c.rights_state='cleared'
          AND c.media_type IN ('image','video','audio'))
      OR (c.source_type='social_post' AND sp.visibility='public'
          AND sp.publication_state='published' AND sp.creator_account_id=c.creator_account_id
          AND c.rights_state IN ('pending','cleared')
          AND (sp.post_type='text' OR (c.rights_state='cleared' AND EXISTS (
              SELECT 1 FROM content_item asset WHERE asset.content_id=sp.attachment_content_id
                AND asset.creator_account_id=c.creator_account_id AND asset.media_type=sp.post_type
                AND asset.source_type='catalogue_asset' AND asset.visibility='public'
                AND asset.publication_state='published' AND asset.moderation_state='approved'
                AND asset.rights_state='cleared' AND asset.availability_state='available'
                AND asset.safety_state IN ('clean','unscanned') AND asset.deleted_at IS NULL)))))"""


def drain_followers(connect):
    if not enabled():
        return 0
    db=connect()
    try:
        with db.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='5000ms'")
            cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended('mobster:realtime:followers',0))")
            if not cur.fetchone()[0]:
                db.rollback()
                return 0
            cur.execute("SELECT enabled FROM mobster_realtime_producer_config WHERE singleton FOR SHARE")
            config=cur.fetchone()
            if not config or not config[0]:
                db.rollback()
                return 0
            cur.execute("""SELECT q.content_id,q.after_account FROM mobster_realtime_follower_pending q
                WHERE EXISTS (SELECT 1 FROM mobster_realtime_producer_config WHERE singleton AND enabled)
                ORDER BY q.updated_at,q.content_id LIMIT 1 FOR UPDATE OF q SKIP LOCKED""")
            job=cur.fetchone()
            if not job:
                db.rollback()
                return 0
            content,after=job
            cur.execute("""SELECT c.creator_account_id FROM content_item c
                JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                LEFT JOIN social_post sp ON sp.post_id=c.content_id
                WHERE c.content_id=%s AND """+PUBLIC_CONTENT,(content,))
            owner=cur.fetchone()
            followers=[]
            if owner:
                cur.execute("""SELECT f.follower_account_id FROM account_follow f
                    JOIN fluxhub_account a ON a.account_id=f.follower_account_id
                    WHERE f.followed_account_id=%s AND a.account_status='active'
                      AND (%s::uuid IS NULL OR f.follower_account_id>%s::uuid)
                      AND NOT EXISTS (SELECT 1 FROM account_block b
                        WHERE (b.blocker_account_id=f.follower_account_id AND b.blocked_account_id=f.followed_account_id)
                           OR (b.blocked_account_id=f.follower_account_id AND b.blocker_account_id=f.followed_account_id))
                    ORDER BY f.follower_account_id LIMIT %s""",(owner[0],after,after,BATCH_SIZE))
                followers=[row[0] for row in cur.fetchall()]
            if followers:
                # Emit generic content invalidations only; no content ID or actor
                # leaves the journal. Account-authorized feed reads decide ranking.
                cur.execute("""INSERT INTO mobster_realtime_pending(account_id,topic)
                    SELECT account_id,'content' FROM unnest(%s::uuid[]) AS f(account_id)
                    WHERE EXISTS (SELECT 1 FROM mobster_realtime_producer_config WHERE singleton AND enabled)""",
                    (followers,))
                cur.execute("SELECT pg_notify('mobster_realtime_pending','ready')")
            if len(followers)<BATCH_SIZE:
                cur.execute("DELETE FROM mobster_realtime_follower_pending WHERE content_id=%s",(content,))
            else:
                cur.execute("""UPDATE mobster_realtime_follower_pending SET after_account=%s,
                    updated_at=clock_timestamp() WHERE content_id=%s""",(followers[-1],content))
        db.commit()
        # A processed empty or ineligible job still counts as progress.
        return 1
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()
