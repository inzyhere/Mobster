ALTER TABLE native_live_room ADD COLUMN audience text NOT NULL DEFAULT 'signed_in'
 CHECK(audience IN ('signed_in','followers')), ADD COLUMN startup_deadline timestamptz,
 ADD COLUMN ended_at timestamptz,
 ADD COLUMN invite_only boolean NOT NULL DEFAULT false;
ALTER TABLE native_live_grant ADD COLUMN session_id uuid REFERENCES fluxhub_auth_session ON DELETE CASCADE;
ALTER TABLE native_live_chat_message ADD COLUMN parent_message_id uuid REFERENCES native_live_chat_message ON DELETE SET NULL;
CREATE TABLE mobster_live_viewer_lease(
 room_id uuid REFERENCES native_live_room ON DELETE CASCADE,account_id uuid REFERENCES fluxhub_account ON DELETE CASCADE,
 expires_at timestamptz NOT NULL,playing boolean NOT NULL DEFAULT false, PRIMARY KEY(room_id,account_id)
);
CREATE TABLE mobster_live_room_ban(
 room_id uuid REFERENCES native_live_room ON DELETE CASCADE,account_id uuid REFERENCES fluxhub_account ON DELETE CASCADE,
 PRIMARY KEY(room_id,account_id)
);
CREATE TABLE mobster_live_edge_cleanup(
 room_id uuid PRIMARY KEY REFERENCES native_live_room ON DELETE CASCADE,
 requested_at timestamptz NOT NULL DEFAULT now(), acknowledged_at timestamptz
);
CREATE TABLE mobster_live_invite(
 room_id uuid REFERENCES native_live_room ON DELETE CASCADE,account_id uuid REFERENCES fluxhub_account ON DELETE CASCADE,
 PRIMARY KEY(room_id,account_id)
);
CREATE FUNCTION mobster_live_allowed(room uuid,viewer uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT EXISTS(SELECT FROM native_live_room r JOIN content_item c USING(content_id)
   WHERE r.room_id=room AND mobster_audience(viewer,c.creator_account_id,r.audience)
    AND NOT EXISTS(SELECT FROM mobster_live_room_ban b WHERE b.room_id=room AND b.account_id=viewer)
    AND r.room_state='broadcasting' AND r.started_at<=now() AND r.scheduled_end>now()
    AND r.heartbeat_at BETWEEN now()-interval '30 seconds' AND now()
    AND (NOT r.invite_only OR EXISTS(SELECT FROM mobster_live_invite i WHERE i.room_id=room AND i.account_id=viewer)))

$$;
CREATE FUNCTION mobster_purge_live_credentials() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.room_state IN ('ended','cancelled') AND OLD.room_state<>NEW.room_state AND
   EXISTS(SELECT FROM content_item WHERE content_id=NEW.content_id AND source_type='live_session') THEN
   NEW.ended_at=now();
   DELETE FROM native_live_grant WHERE room_id=NEW.room_id;
   DELETE FROM mobster_live_viewer_lease WHERE room_id=NEW.room_id;
   DELETE FROM mobster_live_room_ban WHERE room_id=NEW.room_id;
   DELETE FROM mobster_live_invite WHERE room_id=NEW.room_id;
   DELETE FROM mobster_realtime_room_presence WHERE room_id=NEW.room_id;
   DELETE FROM mobster_pulse_room_pause WHERE room_id=NEW.room_id;
   DELETE FROM mobster_pulse_scope WHERE native_room_id=NEW.room_id;
   DELETE FROM mobster_notification WHERE room_id=NEW.room_id;
   DELETE FROM mobster_live_notice_job WHERE room_id=NEW.room_id;
   INSERT INTO mobster_live_edge_cleanup(room_id) VALUES(NEW.room_id) ON CONFLICT DO NOTHING;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER mobster_live_purge BEFORE UPDATE OF room_state ON native_live_room
 FOR EACH ROW EXECUTE FUNCTION mobster_purge_live_credentials();
CREATE OR REPLACE FUNCTION mobster_live_notice_visible(p_room uuid,p_recipient uuid,p_actor uuid)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT p_recipient<>p_actor AND EXISTS (
    SELECT 1 FROM native_live_room r
    JOIN content_item c ON c.content_id=r.content_id AND c.creator_account_id=p_actor
    JOIN fluxhub_account a ON a.account_id=p_actor AND a.account_status='active'
    JOIN fluxhub_account viewer ON viewer.account_id=p_recipient AND viewer.account_status='active'
    JOIN account_follow f ON f.followed_account_id=p_actor AND f.follower_account_id=p_recipient
    WHERE r.room_id=p_room AND r.room_state='broadcasting' AND r.started_at<=now()
      AND r.heartbeat_at BETWEEN now()-interval '90 seconds' AND now()
      AND r.scheduled_end>now()
      AND ((c.source_type='live_session' AND r.startup_deadline IS NOT NULL
        AND mobster_live_allowed(r.room_id,p_recipient)) OR (c.source_type='catalogue_asset' AND c.media_type='video'
      AND c.visibility='public' AND c.publication_state='published' AND c.rights_state='cleared'
      AND c.moderation_state='approved' AND c.safety_state='clean'
      AND c.availability_state='available' AND c.deleted_at IS NULL
      AND mobster_audience(p_recipient,p_actor,'signed_in')))
      AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
        (b.blocker_account_id=p_recipient AND b.blocked_account_id=p_actor)
        OR (b.blocker_account_id=p_actor AND b.blocked_account_id=p_recipient))
 );
$$;
