-- Recipient-scoped notice and appeal intake. No self-approval or automatic
-- restoration. Operator appeal review is a separate future scoped operation.
CREATE TABLE mobster_moderation_appeal (
 appeal_id uuid PRIMARY KEY,
 notice_id uuid UNIQUE NOT NULL REFERENCES mobster_moderation_notice(notice_id) ON DELETE CASCADE,
 recipient_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
 reason text NOT NULL CHECK(reason IN ('mistake','context','rights','other')),
 statement text NOT NULL CHECK(length(btrim(statement)) BETWEEN 1 AND 1000),
 state text NOT NULL DEFAULT 'submitted' CHECK(state IN ('submitted','under_review','upheld','overturned','withdrawn')),
 revision bigint NOT NULL DEFAULT 1 CHECK(revision>0),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX mobster_moderation_appeal_recipient_idx ON mobster_moderation_appeal(recipient_id,created_at,appeal_id);
REVOKE ALL ON mobster_moderation_appeal FROM PUBLIC;
ALTER TABLE mobster_moderation_notice ENABLE ROW LEVEL SECURITY;
ALTER TABLE mobster_moderation_notice FORCE ROW LEVEL SECURITY;
CREATE POLICY mobster_notice_recipient_read ON mobster_moderation_notice FOR SELECT
 USING(recipient_id=nullif(current_setting('mobster.viewer',true),'')::uuid);
CREATE POLICY mobster_notice_recipient_touch ON mobster_moderation_notice FOR UPDATE
 USING(recipient_id=nullif(current_setting('mobster.viewer',true),'')::uuid)
 WITH CHECK(recipient_id=nullif(current_setting('mobster.viewer',true),'')::uuid);
-- Only trusted backend decision writes use INSERT; no consumer route accepts
-- arbitrary recipient or notice fields.
CREATE POLICY mobster_notice_decision_insert ON mobster_moderation_notice FOR INSERT WITH CHECK(true);
ALTER TABLE mobster_moderation_appeal ENABLE ROW LEVEL SECURITY;
ALTER TABLE mobster_moderation_appeal FORCE ROW LEVEL SECURITY;
CREATE POLICY mobster_appeal_recipient_read ON mobster_moderation_appeal FOR SELECT
 USING(recipient_id=nullif(current_setting('mobster.viewer',true),'')::uuid);
CREATE POLICY mobster_appeal_recipient_insert ON mobster_moderation_appeal FOR INSERT
 WITH CHECK(recipient_id=nullif(current_setting('mobster.viewer',true),'')::uuid AND state='submitted' AND revision=1 AND
    EXISTS(SELECT 1 FROM mobster_moderation_notice n WHERE n.notice_id=mobster_moderation_appeal.notice_id AND n.recipient_id=mobster_moderation_appeal.recipient_id AND action='hold'));
CREATE POLICY mobster_appeal_recipient_update ON mobster_moderation_appeal FOR UPDATE
 USING(recipient_id=nullif(current_setting('mobster.viewer',true),'')::uuid AND state IN ('submitted','under_review'))
 WITH CHECK(recipient_id=nullif(current_setting('mobster.viewer',true),'')::uuid AND state='withdrawn');

CREATE FUNCTION mobster_notice_read_only_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (to_jsonb(NEW)-'read_at') IS DISTINCT FROM (to_jsonb(OLD)-'read_at')
    OR (OLD.read_at IS NOT NULL AND NEW.read_at IS DISTINCT FROM OLD.read_at)
 THEN RAISE EXCEPTION 'notice is immutable except first read' USING ERRCODE='42501'; END IF;
 RETURN NEW;
END;
$$;
CREATE TRIGGER mobster_notice_read_guard BEFORE UPDATE ON mobster_moderation_notice
 FOR EACH ROW EXECUTE FUNCTION mobster_notice_read_only_update();
CREATE FUNCTION mobster_appeal_evidence_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (to_jsonb(NEW)-'state'-'revision'-'updated_at') IS DISTINCT FROM (to_jsonb(OLD)-'state'-'revision'-'updated_at')
    OR NEW.revision<>OLD.revision+1
 THEN RAISE EXCEPTION 'immutable appeal submission and monotonic revision required' USING ERRCODE='42501'; END IF;
 RETURN NEW;
END;
$$;
CREATE TRIGGER mobster_appeal_evidence_guard BEFORE UPDATE ON mobster_moderation_appeal
 FOR EACH ROW EXECUTE FUNCTION mobster_appeal_evidence_immutable();
