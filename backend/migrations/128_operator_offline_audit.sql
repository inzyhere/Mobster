-- Offline recovery/provisioning must not masquerade as a runtime session.
ALTER TABLE mobster_operator_audit DROP CONSTRAINT mobster_operator_audit_event_type_check;
ALTER TABLE mobster_operator_audit ADD COLUMN offline_subject_id uuid, ADD COLUMN change_ref text;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_event_types CHECK (
 event_type IN ('login_options','login_verify','session_challenge','refresh','step_up','session_read','logout',
                'owner_provisioned','owner_recovery_locked'));
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_offline_shape CHECK (
 (event_type IN ('owner_provisioned','owner_recovery_locked') AND offline_subject_id IS NOT NULL
     AND actor_id IS NULL AND session_id IS NULL AND outcome='success'
     AND coalesce(length(btrim(change_ref)),0) BETWEEN 1 AND 256)
 OR (event_type NOT IN ('owner_provisioned','owner_recovery_locked') AND offline_subject_id IS NULL AND change_ref IS NULL));
CREATE FUNCTION mobster_operator_audit_offline_only() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
 IF NEW.event_type IN ('owner_provisioned','owner_recovery_locked') AND
  (current_user <> session_user OR NOT EXISTS (
      SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_roles r ON r.oid=c.relowner
      WHERE c.oid='mobster_operator_authority'::regclass AND r.rolname=session_user))
 THEN
   RAISE EXCEPTION 'offline operator audit requires authority owner';
 END IF;
 RETURN NEW;
END;
$$;
CREATE TRIGGER mobster_operator_audit_offline_guard BEFORE INSERT ON mobster_operator_audit
 FOR EACH ROW EXECUTE FUNCTION mobster_operator_audit_offline_only();
