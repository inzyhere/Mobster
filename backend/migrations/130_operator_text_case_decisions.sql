-- Reversible, evidence-bound text moderation. No raw evidence or private
-- messages retained. Consumer report submission stays unchanged.
CREATE TABLE mobster_operator_evidence_review (
 case_id uuid NOT NULL REFERENCES mobster_content_report(report_id) ON DELETE CASCADE,
 session_id uuid NOT NULL REFERENCES mobster_operator_session(session_id) ON DELETE CASCADE,
 revision bigint NOT NULL CHECK(revision>=0),
 text_digest bytea NOT NULL CHECK(octet_length(text_digest)=32),
 reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 expires_at timestamptz NOT NULL,
 PRIMARY KEY(case_id,session_id,revision)
);
CREATE INDEX mobster_operator_evidence_expiry_idx ON mobster_operator_evidence_review(expires_at);
CREATE TABLE mobster_operator_hold (
 hold_id uuid PRIMARY KEY,
 case_id uuid REFERENCES mobster_operator_case(case_id) ON DELETE SET NULL,
 content_id uuid NOT NULL REFERENCES content_item(content_id) ON DELETE CASCADE,
 comment_id uuid REFERENCES mobster_post_comment(comment_id) ON DELETE CASCADE,
 text_digest bytea NOT NULL CHECK(octet_length(text_digest)=32),
 applied_updated_at timestamptz,
 policy_code text NOT NULL CHECK(policy_code IN ('spam','harassment','sexual_content','violence','rights','other')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 released_at timestamptz,
 CHECK((comment_id IS NULL)=(applied_updated_at IS NOT NULL)),
 CHECK(released_at IS NULL OR released_at>=created_at)
);
CREATE UNIQUE INDEX mobster_operator_one_content_hold ON mobster_operator_hold(content_id)
 WHERE comment_id IS NULL AND released_at IS NULL;
CREATE UNIQUE INDEX mobster_operator_one_comment_hold ON mobster_operator_hold(comment_id)
 WHERE comment_id IS NOT NULL AND released_at IS NULL;
CREATE INDEX mobster_operator_hold_case_idx ON mobster_operator_hold(case_id) WHERE released_at IS NULL;
-- The narrow trigger is deliberately owner-executed: ordinary publishers do
-- not need read access to the private hold table. It cannot grant a privilege.
CREATE FUNCTION mobster_operator_content_hold_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
 IF NEW.moderation_state='approved' AND EXISTS(
   SELECT 1 FROM mobster_operator_hold WHERE content_id=NEW.content_id AND comment_id IS NULL AND released_at IS NULL)
 THEN RAISE EXCEPTION 'operator hold prevents approval' USING ERRCODE='42501'; END IF;
 RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION mobster_operator_content_hold_guard() FROM PUBLIC;
CREATE TRIGGER mobster_operator_content_hold_protect BEFORE UPDATE OF moderation_state ON content_item
 FOR EACH ROW EXECUTE FUNCTION mobster_operator_content_hold_guard();
CREATE FUNCTION mobster_operator_comment_hold_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
 IF NEW.state='approved' AND EXISTS(
   SELECT 1 FROM mobster_operator_hold WHERE comment_id=NEW.comment_id AND released_at IS NULL)
 THEN RAISE EXCEPTION 'operator hold prevents approval' USING ERRCODE='42501'; END IF;
 RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION mobster_operator_comment_hold_guard() FROM PUBLIC;
CREATE TRIGGER mobster_operator_comment_hold_protect BEFORE UPDATE OF state ON mobster_post_comment
 FOR EACH ROW EXECUTE FUNCTION mobster_operator_comment_hold_guard();

CREATE TABLE mobster_operator_case_decision (
 decision_id uuid PRIMARY KEY,
 case_id uuid NOT NULL,
 revision bigint NOT NULL CHECK(revision>0),
 actor_id uuid NOT NULL,
 session_id uuid NOT NULL,
 action text NOT NULL CHECK(action IN ('hold','release','dismiss')),
 policy_code text NOT NULL CHECK(policy_code IN ('spam','harassment','sexual_content','violence','rights','other')),
 effect text NOT NULL CHECK(effect IN ('held','restored','released_not_restored','dismissed')),
 occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(case_id,revision)
);
CREATE TRIGGER mobster_operator_decision_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON mobster_operator_case_decision
 FOR EACH STATEMENT EXECUTE FUNCTION mobster_operator_audit_immutable();
REVOKE ALL ON mobster_operator_case_decision FROM PUBLIC;
DO $$
DECLARE grantee_name name;
BEGIN
 FOR grantee_name IN
   SELECT DISTINCT r.rolname FROM pg_catalog.pg_class t
   CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(t.relacl,pg_catalog.acldefault('r',t.relowner))) a
   JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
   WHERE t.oid='mobster_operator_case_decision'::regclass AND a.grantee<>t.relowner
 LOOP
   EXECUTE format('REVOKE ALL ON TABLE mobster_operator_case_decision FROM %I CASCADE',grantee_name);
 END LOOP;
END $$;

-- Durable notice intent, not a claim that a push was delivered. Consumer
-- reads/appeals and delivery worker will be separately scoped by recipient.
CREATE TABLE mobster_moderation_notice (
 notice_id uuid PRIMARY KEY,
 recipient_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
 decision_id uuid NOT NULL REFERENCES mobster_operator_case_decision(decision_id),
 subject_kind text NOT NULL CHECK(subject_kind IN ('content','comment')),
 subject_id uuid NOT NULL,
 action text NOT NULL CHECK(action IN ('hold','release')),
 policy_code text NOT NULL CHECK(policy_code IN ('spam','harassment','sexual_content','violence','rights','other')),
 effect text NOT NULL CHECK(effect IN ('held','restored','released_not_restored')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 read_at timestamptz,
 UNIQUE(recipient_id,decision_id)
);
CREATE INDEX mobster_moderation_notice_recipient_idx ON mobster_moderation_notice(recipient_id,created_at DESC,notice_id);
CREATE TABLE mobster_moderation_notice_outbox (
 notice_id uuid PRIMARY KEY REFERENCES mobster_moderation_notice(notice_id) ON DELETE CASCADE,
 state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','delivered','failed')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
REVOKE ALL ON mobster_operator_evidence_review,mobster_operator_hold,mobster_moderation_notice,mobster_moderation_notice_outbox FROM PUBLIC;

ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_event_types;
ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_case_shape;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_event_types CHECK (
 event_type IN ('login_options','login_verify','session_challenge','refresh','step_up','session_read','logout',
                'owner_provisioned','owner_recovery_locked','overview_read','health_read','case_list','case_read',
                'case_triage','case_evidence','case_decision'));
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_case_shape CHECK (
 (event_type IN ('case_read','case_triage','case_evidence','case_decision') AND outcome='success'
   AND case_id IS NOT NULL AND actor_id IS NOT NULL)
 OR (NOT(event_type IN ('case_read','case_triage','case_evidence','case_decision') AND outcome='success') AND case_id IS NULL));
