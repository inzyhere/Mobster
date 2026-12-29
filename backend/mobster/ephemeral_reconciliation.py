"""Bounded, idempotent cleanup independent of admission and discovery flags."""
from .temporary_media_store import open_store
from .ephemeral_api import Problem


def reconcile(db,*,budget_factory=None,batch_limit=25):
    if type(batch_limit) is not int or not 1<=batch_limit<=25:
        raise ValueError("invalid cleanup batch limit")
    with db.cursor() as c:
        c.execute("SELECT pg_try_advisory_xact_lock(1782319,112)")
        if not c.fetchone()[0]:
            return False
        c.execute("""UPDATE mobster_story_batch SET state='expired'
            WHERE (state='published' AND expires_at<=now()) OR
              (state='uploading' AND created_at<=now()-interval '6 hours') OR
              (state IN ('published','uploading') AND EXISTS(SELECT FROM fluxhub_account
                 WHERE account_id=owner_id AND account_status='deleted'))""")
        c.execute("""INSERT INTO mobster_ephemeral_cleanup(upload_id)
            SELECT upload_id FROM mobster_story_upload u JOIN mobster_story_segment s USING(segment_id)
            JOIN mobster_story_batch b USING(batch_id) WHERE purged_at IS NULL AND
            (s.deleted_at IS NOT NULL OR b.state IN ('deleted','expired','cancelled'))
            AND NOT EXISTS(SELECT FROM mobster_ephemeral_cleanup q WHERE q.upload_id=u.upload_id)
            LIMIT 100 ON CONFLICT DO NOTHING""")
        # Worker runs independently of Story admission. Completion marks the
        # row verified only after fsync/rename; a later transaction discards
        # upload parts to preserve restart recovery without keeping copies.
        c.execute("""SELECT u.upload_id,u.provider,u.provider_version FROM mobster_story_upload u
            WHERE u.provider IN ('private_fs','story_s3','story_b2') AND u.verified_at IS NOT NULL
            AND u.purged_at IS NULL AND EXISTS(
              SELECT FROM mobster_story_upload_part p WHERE p.upload_id=u.upload_id)
            AND NOT EXISTS(SELECT FROM mobster_ephemeral_cleanup q WHERE q.upload_id=u.upload_id)
            AND (u.provider<>'story_b2' OR NOT EXISTS(SELECT FROM mobster_story_b2_write_attempt w
                WHERE w.upload_id=u.upload_id AND w.last_attempt_at>clock_timestamp()-interval '10 minutes'))
            ORDER BY u.verified_at,u.upload_id LIMIT %s FOR UPDATE OF u SKIP LOCKED""",(batch_limit,))
        for key,provider,version in c.fetchall():
            try:
                if provider=='story_b2':
                    open_store(provider,budget_factory=budget_factory).clear_parts(key,version)
                else:
                    open_store(provider).clear_parts(key)
            except (OSError,Problem):
                continue
            c.execute("DELETE FROM mobster_story_upload_part WHERE upload_id=%s",(key,))
        c.execute("""SELECT q.upload_id,u.segment_id,u.provider,u.provider_first_empty_at FROM mobster_ephemeral_cleanup q JOIN mobster_story_upload u USING(upload_id)
            WHERE q.next_attempt_at<=now() AND provider IN ('private_fs','story_s3','story_b2')
            AND (u.provider<>'story_b2' OR (
                (u.provider_first_empty_at IS NULL OR u.provider_first_empty_at<=clock_timestamp()-interval '10 minutes')
                AND NOT EXISTS(SELECT FROM mobster_story_b2_write_attempt w
                WHERE w.upload_id=u.upload_id AND w.last_attempt_at>clock_timestamp()-interval '10 minutes')))
            ORDER BY next_attempt_at LIMIT %s FOR UPDATE SKIP LOCKED""",(batch_limit,))
        for key,segment,provider,first_empty in c.fetchall():
            try:
                if provider=='story_b2':
                    removed=open_store(provider,budget_factory=budget_factory).remove(key)
                    if first_empty is None or removed:
                        c.execute("UPDATE mobster_story_upload SET provider_first_empty_at=clock_timestamp() WHERE upload_id=%s",(key,))
                        c.execute("UPDATE mobster_ephemeral_cleanup SET next_attempt_at=clock_timestamp()+interval '10 minutes' WHERE upload_id=%s",(key,))
                        continue
                else:
                    open_store(provider).remove(key)
            except (OSError,Problem):
                c.execute("""UPDATE mobster_ephemeral_cleanup SET attempts=attempts+1,
                 next_attempt_at=now()+(ARRAY[1,5,15,60])[least(4,attempts+1)]*interval '1 minute' WHERE upload_id=%s""",(key,))
                continue
            c.execute("DELETE FROM mobster_story_view WHERE segment_id=%s",(segment,))
            c.execute("UPDATE mobster_story_segment SET caption='',alt_text='' WHERE segment_id=%s",(segment,))
            c.execute("DELETE FROM mobster_story_upload_part WHERE upload_id=%s",(key,))
            c.execute("UPDATE mobster_story_upload SET purged_at=now() WHERE upload_id=%s",(key,))
            c.execute("DELETE FROM mobster_ephemeral_cleanup WHERE upload_id=%s",(key,))
        c.execute("""DELETE FROM mobster_story_batch b WHERE created_at<now()-interval '30 days'
          AND NOT EXISTS(SELECT FROM mobster_story_segment s JOIN mobster_story_upload USING(segment_id)
          WHERE s.batch_id=b.batch_id AND purged_at IS NULL)""")
        c.execute("DELETE FROM mobster_dm_verification_event WHERE expires_at<=now()")
        c.execute("DELETE FROM mobster_dm_transfer WHERE expires_at<=now()")
        c.execute("DELETE FROM mobster_dm_message WHERE expires_at<=now()")
        c.execute("DELETE FROM mobster_dm_conversation WHERE state='request' AND created_at<=now()-interval '7 days'")
        c.execute("""DELETE FROM mobster_dm_device d WHERE state='revoked' OR EXISTS(SELECT FROM fluxhub_auth_session s
            JOIN fluxhub_account a USING(account_id) WHERE s.session_id=d.session_id AND
            (s.revoked_at IS NOT NULL OR a.account_status='deleted'))""")
        c.execute("DELETE FROM mobster_live_viewer_lease WHERE expires_at<=now()")
        c.execute("""DELETE FROM native_live_chat_message m USING native_live_room r
            WHERE m.room_id=r.room_id AND r.ended_at IS NOT NULL AND NOT EXISTS(
            SELECT FROM native_live_chat_report WHERE message_id=m.message_id)""")
        c.execute("""WITH gone AS (DELETE FROM native_live_room r WHERE ended_at<now()-interval '7 days'
            AND NOT EXISTS(SELECT FROM native_live_chat_message m WHERE m.room_id=r.room_id)
            RETURNING content_id) DELETE FROM content_item WHERE content_id IN (SELECT content_id FROM gone)
            AND source_type='live_session' AND publication_state='removed'""")
        c.execute("DELETE FROM mobster_resource_reservation WHERE created_at<now()-interval '32 days'")
        c.execute("DELETE FROM mobster_story_b2_daily_usage WHERE period<(clock_timestamp() AT TIME ZONE 'UTC')::date-32")
        c.execute("""DELETE FROM mobster_story_b2_write_attempt w WHERE last_attempt_at<now()-interval '32 days'
            AND NOT EXISTS(SELECT FROM mobster_story_upload u WHERE u.upload_id=w.upload_id AND u.purged_at IS NULL)""")

    return True
