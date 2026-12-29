-- Additive privacy overlay. Existing accounts and approved relationships are untouched.
CREATE TABLE mobster_account_privacy (
 account_id uuid PRIMARY KEY REFERENCES fluxhub_account ON DELETE CASCADE,
 account_mode text NOT NULL DEFAULT 'public' CHECK(account_mode IN ('public','private')),
 privacy_revision bigint NOT NULL DEFAULT 0,
 allow_message_requests boolean NOT NULL DEFAULT true,
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE mobster_follow_request (
 requester_id uuid REFERENCES fluxhub_account ON DELETE CASCADE,
 recipient_id uuid REFERENCES fluxhub_account ON DELETE CASCADE,
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(requester_id,recipient_id), CHECK(requester_id<>recipient_id)
);
CREATE INDEX mobster_requests_inbox ON mobster_follow_request(recipient_id,created_at DESC,requester_id);

CREATE FUNCTION mobster_audience(viewer uuid,author uuid,audience text) RETURNS boolean
LANGUAGE sql STABLE AS $$
 SELECT EXISTS(SELECT FROM fluxhub_account v,fluxhub_account a
   WHERE v.account_id=viewer AND a.account_id=author AND a.account_status='active' AND v.account_status='active')
 AND NOT EXISTS(SELECT FROM account_block WHERE (blocker_account_id,blocked_account_id)
   IN ((viewer,author),(author,viewer)))
 AND (viewer=author OR EXISTS(SELECT FROM account_follow WHERE follower_account_id=viewer
   AND followed_account_id=author) OR (audience='signed_in' AND NOT EXISTS(
    SELECT FROM mobster_account_privacy WHERE account_id=author AND account_mode='private')))
$$;

-- Protect all existing content projections including joins in legacy endpoints.
-- Neither a pooled connection nor an anonymous request inherits the previous caller.
ALTER TABLE content_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE content_item FORCE ROW LEVEL SECURITY;
CREATE POLICY mobster_content_access ON content_item FOR SELECT USING (
 source_type='live_session' OR NOT EXISTS (SELECT FROM mobster_account_privacy p
             WHERE p.account_id=creator_account_id AND p.account_mode='private')
 OR mobster_audience(nullif(current_setting('mobster.viewer',true),'')::uuid,creator_account_id,'followers')
);
CREATE POLICY mobster_content_add ON content_item FOR INSERT WITH CHECK (true);
CREATE POLICY mobster_content_change ON content_item FOR UPDATE USING (true);
CREATE POLICY mobster_content_remove ON content_item FOR DELETE USING (true);

CREATE FUNCTION mobster_private_follow_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT FROM mobster_account_privacy WHERE account_id=NEW.followed_account_id
        AND account_mode='private') AND NOT EXISTS(SELECT FROM mobster_follow_request
        WHERE requester_id=NEW.follower_account_id AND recipient_id=NEW.followed_account_id
        AND recipient_id=nullif(current_setting('mobster.approver',true),'')::uuid)
 AND NOT EXISTS(SELECT FROM account_follow WHERE follower_account_id=NEW.follower_account_id
        AND followed_account_id=NEW.followed_account_id) THEN
   RAISE EXCEPTION 'follow approval required' USING ERRCODE='42501';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER mobster_private_follow BEFORE INSERT ON account_follow
 FOR EACH ROW EXECUTE FUNCTION mobster_private_follow_guard();
