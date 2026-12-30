"""Portable runtime ACL manifest, reviewed through migration 145.

This is infrastructure-owner-only configuration, never an application endpoint.
Preserve the historic consumer-table CRUD contract without granting newly
created tables, authority, immutable audit ledgers or internal SQL helpers.
"""
LEGACY_CRUD = frozenset("""
account_block account_follow api_rate_limit_bucket content_asset_moderation_review
content_asset_publication content_asset_rights_declaration content_item content_item_topic
content_safety_assessment content_topic feed_event feed_item_feedback feed_session
feed_session_item fluxhub_account fluxhub_auth_audit_event fluxhub_auth_refresh_token
fluxhub_auth_session fluxhub_content_storage_location fluxhub_passkey_challenge
fluxhub_passkey_credential fluxhub_recovery_link fluxhub_upload_outbox fluxhub_upload_session
mobster_account_privacy mobster_auth_identity mobster_caption_daily_traffic
mobster_comment_like mobster_comment_media mobster_comment_review mobster_content_report
mobster_creator_cloud_attempt mobster_creator_cloud_connection
mobster_creator_multipart_intent mobster_creator_multipart_session
mobster_creator_storage_reservation mobster_creator_suppression
mobster_creator_upload_publication mobster_custom_video_thumbnail mobster_discussion_target
mobster_dm_conversation mobster_dm_device mobster_dm_envelope mobster_dm_identity
mobster_dm_message mobster_dm_one_time_key mobster_dm_transfer mobster_dm_transfer_page
mobster_dm_verification_event mobster_email_signup_challenge mobster_email_signup_ticket
mobster_engagement_sync mobster_ephemeral_cleanup mobster_ephemeral_maintenance
mobster_external_subscription mobster_firebase_identity mobster_follow_request
mobster_hls_object mobster_hls_package mobster_library_entry mobster_library_mutation_receipt
mobster_live_edge_cleanup mobster_live_invite mobster_live_notice_job mobster_live_room_ban
mobster_live_rotation_reservation mobster_live_rotation_slot mobster_live_viewer_lease
mobster_notification mobster_notification_preference mobster_password_credential
mobster_phone_signup_challenge mobster_phone_signup_ticket mobster_post_comment
mobster_private_media_transition mobster_profile_avatar mobster_profile_photo_draft
mobster_publication_notice_job mobster_pulse_live_check mobster_pulse_moment
mobster_pulse_participant mobster_pulse_provider_budget mobster_pulse_rate
mobster_pulse_room_pause mobster_pulse_scope mobster_push_device mobster_push_outbox
mobster_realtime_account_event mobster_realtime_account_head mobster_realtime_follower_pending
mobster_realtime_pending mobster_realtime_producer_config mobster_realtime_room_presence
mobster_resource_budget mobster_resource_reservation mobster_story_b2_daily_usage
mobster_story_b2_write_attempt mobster_story_batch mobster_story_report mobster_story_segment
mobster_story_upload mobster_story_upload_part mobster_story_view mobster_terabox_device
mobster_terabox_manifest mobster_terabox_traffic mobster_user_profile
mobster_verified_account_email mobster_verified_account_phone mobster_video_caption
mobster_video_crawl_source mobster_video_demand mobster_video_discovery_topic
mobster_video_provider_budget mobster_video_rendition mobster_video_search_document
mobster_video_search_history mobster_video_search_history_settings
mobster_video_search_safety_review mobster_video_thumbnail mobster_video_validation
mobster_video_watch_job mobster_visual_download_permission music_offline_permission
music_playlist music_playlist_track music_recent_track native_live_chat_message
native_live_chat_report native_live_chat_review native_live_grant native_live_room social_post
social_post_idempotency social_post_moderation_review social_post_rights_declaration
""".split())
READ_ONLY = frozenset("""
fluxhub_schema_migration mobster_feature_activation fluxhub_moderator
mobster_caption_source mobster_general_video_search_document mobster_public_video_search_document
mobster_operator_authority mobster_moderation_appeal_resolution
""".split())
# Explicit runtime operations taken from the current services. Independent
# read/write checks in the restricted-role operator tests remain mandatory.
SCOPED = {
    'mobster_auth_factor': 'SELECT,INSERT,UPDATE,DELETE',
    'mobster_factor_challenge': 'SELECT,INSERT,UPDATE,DELETE',
    'mobster_factor_attempt_budget': 'SELECT,INSERT,UPDATE,DELETE',
    'mobster_factor_recovery_code': 'SELECT,INSERT,UPDATE,DELETE',
    'mobster_factor_reset_ticket': 'SELECT,INSERT,UPDATE,DELETE',
    'mobster_operator_credential_state': 'SELECT,UPDATE',
    'mobster_operator_session': 'SELECT,INSERT,UPDATE',
    'mobster_operator_spent_refresh': 'SELECT,INSERT',
    'mobster_operator_proof_challenge': 'SELECT,INSERT,UPDATE,DELETE',
    'mobster_operator_step_up': 'SELECT,INSERT,UPDATE,DELETE',
    'mobster_operator_audit': 'INSERT',
    'mobster_operator_case': 'SELECT,INSERT,UPDATE',
    'mobster_operator_evidence_review': 'SELECT,INSERT,UPDATE',
    'mobster_operator_hold': 'SELECT,INSERT,UPDATE',
    'mobster_operator_case_decision': 'INSERT',
    'mobster_moderation_notice': 'SELECT,INSERT,UPDATE',
    'mobster_moderation_notice_outbox': 'SELECT,INSERT,UPDATE',
    'mobster_rights_reference': 'SELECT,INSERT,UPDATE',
    'mobster_operator_rights_event': 'INSERT',
    'mobster_moderation_appeal': 'SELECT,INSERT,UPDATE',
    'mobster_operator_media_grant': 'SELECT,INSERT,UPDATE',
    'mobster_operator_media_review': 'SELECT,INSERT,UPDATE',
    'mobster_moderation_push_job': 'SELECT,UPDATE,DELETE',
    'mobster_status_push_job': 'SELECT,UPDATE',
}
# None of the protected underlying appeal/claim/candidate/account tables,
# retirement marker, status event records or private evidence tables is
# granted directly. Only these exact proof-bound application entry points
# (and bounded maintenance) need explicit EXECUTE beyond existing PUBLIC
# functions.
EXECUTE = (
    'mobster_operator_appeal_page(uuid,bytea,text,integer,uuid)',
    'mobster_operator_appeal_detail(uuid,bytea,uuid)',
    'mobster_operator_appeal_evidence(uuid,bytea,uuid,bytea)',
    'mobster_operator_appeal_prepare(uuid,bytea,uuid,bytea)',
    'mobster_operator_appeal_finish(uuid,bytea,uuid,bytea,uuid)',
    'mobster_operator_account_lookup(uuid,bytea,text)',
    'mobster_operator_account_detail(uuid,bytea,uuid)',
    'mobster_operator_account_revoke_sessions(uuid,bytea,uuid,bytea)',
    'mobster_operator_candidate_detail(uuid,bytea,uuid,uuid)',
    'mobster_operator_candidate_review_write(uuid,bytea,uuid,uuid,bytea)',
    'mobster_rights_claim_refs(bytea,uuid)',
    'mobster_rights_claim_candidates(bytea,uuid,uuid)',
    'mobster_rights_claim_list(bytea,uuid)',
    'mobster_rights_claim_submit(bytea,uuid,uuid,bigint,text,bytea,boolean)',
    'mobster_rights_claim_withdraw(bytea,uuid,bigint)',
    'mobster_rights_claim_expire()',
    'mobster_operator_claim_list(uuid,bytea,uuid)',
    'mobster_operator_claim_detail(uuid,bytea,uuid)',
    'mobster_operator_claim_evidence(uuid,bytea,uuid,bytea)',
    'mobster_operator_claim_decide(uuid,bytea,uuid,bytea)',
    'mobster_status_push_destination(bytea,uuid,uuid)',
    'mobster_status_push_expire()',
)

# Revoke default PUBLIC execution as well: pg_restore --no-privileges
# intentionally discards the source ACLs and gives functions default EXECUTE.
# Unknown SECURITY DEFINER routines are likewise never public by default in
# the portable schema. The only public definers are boolean retirement gates.
PUBLIC_DEFINER = frozenset(('mobster_legacy_review_allowed','mobster_legacy_review_retired'))
INTERNAL = frozenset("""
mobster_operator_content_hold_guard mobster_operator_comment_hold_guard
mobster_operator_enable_after_retirement mobster_operator_appeal_admitted
mobster_appeal_decision_payload mobster_operator_account_project
mobster_operator_candidate_snapshot mobster_rights_claim_owner
mobster_claim_candidate_snapshot mobster_rights_claim_project
mobster_claim_reference_current mobster_operator_claim_current
mobster_claim_review_metadata mobster_moderation_push_enqueue
mobster_moderation_push_cancel_read mobster_status_push_enqueue
mobster_status_push_appeal_trigger mobster_status_push_claim_trigger
mobster_status_push_claim_withdraw_trigger mobster_require_active_publication_creator
""".split())


def privileges(name):
    if name in READ_ONLY:
        return 'SELECT'
    if name in LEGACY_CRUD:
        return 'SELECT,INSERT,UPDATE,DELETE'
    return SCOPED.get(name, '')


def apply(db, schema, role):
    from psycopg import sql
    identifier, principal = sql.Identifier(schema), sql.Identifier(role)
    db.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(identifier,principal))
    db.execute(sql.SQL("REVOKE CREATE ON SCHEMA {} FROM {}").format(identifier,principal))
    # Undo prior portable installer grants only from this dedicated role,
    # never from unrelated identities. The portable bootstrap excludes
    # elevated membership and gives this login no schema CREATE.
    for kind in ('TABLES','FUNCTIONS','SEQUENCES'):
        db.execute(sql.SQL("REVOKE ALL ON ALL {} IN SCHEMA {} FROM {}").format(
            sql.SQL(kind),identifier,principal))
    # The isolated portable schema is not a shared/public database. A
    # no-ACL restore must not silently expose protected relations or routines.
    for kind in ('TABLES','SEQUENCES'):
        db.execute(sql.SQL("REVOKE ALL ON ALL {} IN SCHEMA {} FROM PUBLIC").format(
            sql.SQL(kind),identifier))
    restricted_names=INTERNAL|{sig.split('(',1)[0] for sig in EXECUTE}
    routines=db.execute("""SELECT p.proname,pg_catalog.oidvectortypes(p.proargtypes),p.prosecdef
      FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
      WHERE n.nspname=%s AND p.prokind IN ('f','w')""",(schema,)).fetchall()
    for function,args,definer in routines:
        if function in restricted_names or (definer and (function not in PUBLIC_DEFINER or args != '')):
            db.execute(sql.SQL("REVOKE ALL ON FUNCTION {}({}) FROM PUBLIC").format(
                sql.Identifier(schema,function),sql.SQL(args)))
    rows=db.execute("""SELECT c.relname,c.oid FROM pg_catalog.pg_class c
      JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname=%s AND c.relkind IN ('r','p','v','m','f')""",(schema,)).fetchall()
    by_acl={}
    for name,oid in rows:
        # Clear any old explicit column-level grants to our own runtime.
        cols=db.execute("""SELECT attname FROM pg_catalog.pg_attribute
          WHERE attrelid=%s AND attnum>0 AND NOT attisdropped AND attacl IS NOT NULL""",(oid,)).fetchall()
        if cols:
            db.execute(sql.SQL("REVOKE ALL ({}) ON TABLE {} FROM {}").format(
                sql.SQL(',').join(sql.Identifier(c[0]) for c in cols),sql.Identifier(schema,name),principal))
        allowed=privileges(name)
        if allowed:by_acl.setdefault(allowed,[]).append(sql.Identifier(schema,name))
    for allowed,targets in by_acl.items():
        db.execute(sql.SQL("GRANT {} ON TABLE {} TO {}").format(
            sql.SQL(allowed),sql.SQL(',').join(targets),principal))
    # Only sequences owned by a reviewed insertable relation.
    sequences=db.execute("""SELECT DISTINCT seq.relname,tab.relname
      FROM pg_catalog.pg_class seq JOIN pg_catalog.pg_namespace ns ON ns.oid=seq.relnamespace
      JOIN pg_catalog.pg_depend d ON d.classid='pg_class'::regclass AND d.objid=seq.oid
         AND d.refclassid='pg_class'::regclass AND d.deptype IN ('a','i')
      JOIN pg_catalog.pg_class tab ON tab.oid=d.refobjid
      WHERE ns.nspname=%s AND seq.relkind='S' AND tab.relnamespace=ns.oid""",(schema,)).fetchall()
    for sequence,table in sequences:
        if 'INSERT' in privileges(table).split(','):
            db.execute(sql.SQL("GRANT SELECT,USAGE ON SEQUENCE {} TO {}").format(
                sql.Identifier(schema,sequence),principal))
    for signature in EXECUTE:
        function,args=signature[:-1].split('(',1)
        db.execute(sql.SQL("GRANT EXECUTE ON FUNCTION {}({}) TO {}").format(
            sql.Identifier(schema,function),sql.SQL(args),principal))
    # Fail closed if direct/inherited grants permit unexpected table actions,
    # including column privileges. No modifying arbitrary owner ACLs here.
    effective=db.execute("""SELECT c.relname,p.kind
      FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
      CROSS JOIN unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','TRIGGER','REFERENCES']) p(kind)
      WHERE n.nspname=%s AND c.relkind IN ('r','p','v','m','f')
      AND (pg_catalog.has_table_privilege(%s::name,c.oid,p.kind)
        OR CASE WHEN p.kind IN ('SELECT','INSERT','UPDATE','REFERENCES')
             THEN pg_catalog.has_any_column_privilege(%s::name,c.oid,p.kind) ELSE false END)
      """,(schema,role,role)).fetchall()
    for name,kind in effective:
        if kind not in privileges(name).split(','):
            raise RuntimeError('unexpected portable runtime relation privilege')
    # A role membership must not restore an internal function whose PUBLIC
    # execute permission was removed. Normal existing PUBLIC helpers retain
    # their existing contract; only reviewed exact restricted endpoints gain
    # a new direct runtime grant.
    allowed_oids=set()
    for signature in EXECUTE:
        function,args=signature[:-1].split('(',1)
        qualified=sql.Identifier(schema,function).as_string(db)+'('+args+')'
        oid=db.execute("SELECT pg_catalog.to_regprocedure(%s)::oid",(qualified,)).fetchone()[0]
        if oid is None:raise RuntimeError('reviewed runtime function missing')
        allowed_oids.add(oid)
    actual=db.execute("""SELECT p.oid FROM pg_catalog.pg_proc p
      JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname=%s
      AND pg_catalog.has_function_privilege(%s::name,p.oid,'EXECUTE')
      AND NOT EXISTS(SELECT 1 FROM pg_catalog.aclexplode(coalesce(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
       WHERE a.grantee=0 AND a.privilege_type='EXECUTE')
      """,(schema,role)).fetchall()
    if any(oid not in allowed_oids for (oid,) in actual):
        raise RuntimeError('unexpected portable runtime restricted function privilege')
