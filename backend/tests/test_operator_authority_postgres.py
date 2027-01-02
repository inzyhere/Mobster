"""Operator schema checks on a disposable local auth database, never production."""
import os
import secrets
import tempfile
import unittest
import uuid

from backend.tests.native_postgres import NativePostgres, native_available
from mobster.migrations import apply_migrations

DSN=os.environ.get('MOBSTER_AUTH_TEST_DATABASE_URL')


@unittest.skipUnless(DSN or native_available(), 'requires disposable PostgreSQL')
class OperatorAuthorityPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg.conninfo import conninfo_to_dict
        if DSN:
            opts=conninfo_to_dict(DSN)
            if not opts.get('host','').startswith('/') or not opts.get('dbname','').startswith('auth_'):
                raise RuntimeError('operator tests require local isolated auth database')
            cls.dsn=DSN
        else:
            root=tempfile.TemporaryDirectory()
            cls.addClassCleanup(root.cleanup)
            server=NativePostgres(root.name)
            cls.addClassCleanup(server.cleanup)
            cls.dsn=server.get_uri()
        cls.schema='operator_trial_'+uuid.uuid4().hex
        with psycopg.connect(cls.dsn) as db:
            db.execute('CREATE SCHEMA '+cls.schema)
        cls.addClassCleanup(cls.cleanup_schema)
        with cls.db() as db:
            assert 125 in apply_migrations(db)
        with cls.db() as db:
            assert not apply_migrations(db)

    @classmethod
    def db(cls):
        import psycopg
        return psycopg.connect(cls.dsn,options='-c search_path='+cls.schema+',public')

    @classmethod
    def cleanup_schema(cls):
        import psycopg
        with psycopg.connect(cls.dsn) as db:
            db.execute('DROP SCHEMA '+cls.schema+' CASCADE')

    def test_no_default_owner_and_no_public_authority(self):
        with self.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_operator_authority').fetchone()[0],0)
            self.assertEqual(db.execute("""SELECT count(*) FROM pg_class c CROSS JOIN LATERAL
              aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
              WHERE c.oid='mobster_operator_authority'::regclass AND a.grantee=0""").fetchone()[0],0)

    def test_feed_session_is_not_an_alternate_suspended_account_credential(self):
        from mobster.feed_repository import PostgresFeedRepository,InvalidFeedSession
        aid=uuid.uuid4()
        with self.db() as db:
            db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)",(aid,'feed_fixture_'+aid.hex[:13]))
            repo=PostgresFeedRepository(db,secrets.token_bytes(32))
            account_token=repo.issue_feed_session(account_id=aid)['feedSessionToken']
            anonymous_token=repo.issue_feed_session()['feedSessionToken']
            self.assertEqual(repo._resolve_session(account_token)[1],str(aid))
            self.assertIsNone(repo._resolve_session(anonymous_token)[1])
            db.execute("UPDATE fluxhub_account SET account_status='suspended' WHERE account_id=%s",(aid,))
            with self.assertRaises(InvalidFeedSession):repo._resolve_session(account_token)
            with self.assertRaises(InvalidFeedSession):repo.issue_feed_session(account_id=aid)
            self.assertIsNone(repo._resolve_session(anonymous_token)[1])
            db.rollback()

    def test_inactive_creator_cannot_publish_catalogue_or_social_rows(self):
        import psycopg
        aid, active, draft, projection, fresh, other = (uuid.uuid4() for _ in range(6))
        insert = """INSERT INTO content_item(content_id,creator_account_id,source_type,
          media_type,title,publication_state,published_at)
          VALUES (%s,%s,%s,'text','Synthetic',%s,
            CASE WHEN %s='published' THEN now() ELSE NULL END)"""
        with self.db() as db:
            for account in (aid,active):
                db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)",
                    (account,'publication_'+account.hex[:13]))
            db.execute(insert,(draft,aid,'catalogue_asset','draft','draft'))
            db.execute(insert,(projection,aid,'social_post','published','published'))
            db.execute(insert,(other,active,'catalogue_asset','published','published'))
            db.execute("UPDATE fluxhub_account SET account_status='suspended' WHERE account_id=%s",(aid,))
            # A caller-created temporary table must not spoof the real account.
            db.execute("CREATE TEMP TABLE fluxhub_account(account_id uuid,account_status text) ON COMMIT DROP")
            db.execute("INSERT INTO pg_temp.fluxhub_account VALUES (%s,'active')",(aid,))
            with self.assertRaisesRegex(psycopg.errors.CheckViolation,'active creator'), db.transaction():
                db.execute(insert,(fresh,aid,'catalogue_asset','published','published'))
            with self.assertRaisesRegex(psycopg.errors.CheckViolation,'active creator'), db.transaction():
                db.execute("UPDATE content_item SET publication_state='published',published_at=now() WHERE content_id=%s",(draft,))
            with self.assertRaisesRegex(psycopg.errors.CheckViolation,'active creator'), db.transaction():
                db.execute("""INSERT INTO social_post(post_id,creator_account_id,post_type,body_text,visibility)
                  VALUES(%s,%s,'text','Synthetic','public')""",(projection,aid))
            # Existing content can be moderated/withdrawn; the fence must not
            # prevent normal cleanup or an active account's new publication.
            db.execute("UPDATE content_item SET moderation_state='removed' WHERE content_id=%s",(projection,))
            db.execute("UPDATE content_item SET publication_state='removed' WHERE content_id=%s",(projection,))
            db.execute(insert,(fresh,active,'catalogue_asset','published','published'))
            self.assertEqual(db.execute("SELECT publication_state FROM content_item WHERE content_id=%s",(draft,)).fetchone()[0],'draft')
            db.rollback()

    def test_publication_and_account_status_updates_serialize(self):
        import psycopg
        aid, item, another = (uuid.uuid4() for _ in range(3))
        insert = """INSERT INTO content_item(content_id,creator_account_id,
          media_type,title,publication_state,published_at)
          VALUES (%s,%s,'text','Synthetic','published',now())"""
        # The fixture is committed only in the disposable per-class schema
        # to make it visible to two independent connections.
        with self.db() as db:
            db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)",
                (aid,'publication_lock_'+aid.hex[:13]))
        try:
            with self.db() as publisher, self.db() as status:
                publisher.execute(insert,(item,aid))
                status.execute("SET LOCAL lock_timeout='250ms'")
                with self.assertRaises(psycopg.errors.LockNotAvailable), status.transaction():
                    status.execute("UPDATE fluxhub_account SET account_status='suspended' WHERE account_id=%s",(aid,))
                publisher.rollback()
                status.execute("UPDATE fluxhub_account SET account_status='suspended' WHERE account_id=%s",(aid,))
                status.commit()
                with self.assertRaisesRegex(psycopg.errors.CheckViolation,'active creator'), publisher.transaction():
                    publisher.execute(insert,(another,aid))
                publisher.rollback()
        finally:
            with self.db() as db:
                db.execute("DELETE FROM content_item WHERE creator_account_id=%s",(aid,))
                db.execute("DELETE FROM fluxhub_account WHERE account_id=%s",(aid,))

    def test_portable_acl_does_not_regrant_private_authority_or_helpers(self):
        from psycopg import sql
        from mobster.portable_runtime_acl import apply,EXECUTE
        role='portable_acl_'+uuid.uuid4().hex
        with self.db() as db:
            principal=sql.Identifier(role)
            schema=sql.Identifier(self.schema)
            db.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER NOBYPASSRLS").format(principal))
            # Reproduce the previous installer's broad grants and a future
            # relation the current runtime manifest has not reviewed.
            db.execute("CREATE TABLE unreviewed_future_operator_record (id int)")
            db.execute("CREATE FUNCTION unreviewed_future_operator_helper() RETURNS boolean LANGUAGE sql SECURITY DEFINER AS 'SELECT true'")
            db.execute(sql.SQL("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(schema,principal))
            db.execute(sql.SQL("GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA {} TO {}").format(schema,principal))
            db.execute(sql.SQL("GRANT UPDATE(enabled) ON mobster_operator_authority TO {}").format(principal))
            # Restore with --no-privileges returns a SECURITY DEFINER to
            # default PUBLIC EXECUTE, even if its original migration revoked it.
            db.execute("GRANT EXECUTE ON FUNCTION mobster_status_push_enqueue(uuid,text,uuid) TO PUBLIC")
            db.execute("GRANT EXECUTE ON FUNCTION mobster_operator_claim_decide(uuid,bytea,uuid,bytea) TO PUBLIC")
            apply(db,self.schema,role)
            apply(db,self.schema,role)  # repeat migrations/provisioning
            def table(name,priv):
                return db.execute("SELECT has_table_privilege(%s,%s,%s)",(role,self.schema+'.'+name,priv)).fetchone()[0]
            def function(signature):
                return db.execute("SELECT has_function_privilege(%s,%s,'EXECUTE')",(role,self.schema+'.'+signature)).fetchone()[0]
            self.assertTrue(table('mobster_operator_authority','SELECT'))
            self.assertFalse(table('mobster_operator_authority','UPDATE'))
            self.assertFalse(db.execute("SELECT has_column_privilege(%s,'mobster_operator_authority','enabled','UPDATE')",(role,)).fetchone()[0])
            self.assertTrue(table('mobster_operator_audit','INSERT'))
            self.assertFalse(table('mobster_operator_audit','UPDATE'))
            self.assertFalse(table('mobster_operator_audit','DELETE'))
            self.assertFalse(table('mobster_legacy_review_retirement','SELECT'))
            self.assertFalse(table('mobster_rights_claim','SELECT'))
            self.assertFalse(table('mobster_operator_claim_evidence_review','INSERT'))
            self.assertFalse(table('unreviewed_future_operator_record','SELECT'))
            self.assertFalse(function('unreviewed_future_operator_helper()'))
            self.assertTrue(table('content_item','SELECT'))
            self.assertTrue(table('mobster_factor_reset_ticket','INSERT'))
            for signature in EXECUTE:self.assertTrue(function(signature),signature)
            self.assertTrue(function('mobster_legacy_review_allowed()'))
            self.assertFalse(db.execute("SELECT EXISTS(SELECT 1 FROM pg_proc p CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE p.oid='mobster_operator_claim_decide(uuid,bytea,uuid,bytea)'::regprocedure AND a.grantee=0 AND a.privilege_type='EXECUTE')").fetchone()[0])
            for signature in ('mobster_operator_appeal_admitted(uuid,bytea,text,text,bytea,boolean)',
                'mobster_operator_account_project(uuid,uuid)','mobster_operator_candidate_snapshot(uuid,uuid,uuid)',
                'mobster_rights_claim_owner(bytea,boolean)','mobster_claim_candidate_snapshot(uuid,uuid,uuid)',
                'mobster_claim_reference_current(uuid,uuid,uuid)','mobster_operator_claim_current(uuid,uuid)',
                'mobster_status_push_enqueue(uuid,text,uuid)','mobster_require_active_publication_creator()'):
                self.assertFalse(function(signature),signature)
            db.rollback()

    def test_singleton_and_expiry_constraints(self):
        import psycopg
        account,other,device,session,factor=(uuid.uuid4() for _ in range(5))
        # Rollback synthetic provisioning even when the assertions pass.
        with self.db() as db:
            for aid in (account,other):
                db.execute('INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)',
                           (aid,'operator_'+aid.hex[:15]))
            sql="""INSERT INTO mobster_operator_authority(account_id,generation,rp_id,origin,
                credential_id,credential_public_key,device_id,device_public_key,change_ref)
                VALUES (%s,1,'admin.example.invalid','https://admin.example.invalid',%s,%s,%s,%s,'synthetic')"""
            db.execute(sql,(account,secrets.token_bytes(32),secrets.token_bytes(64),device,secrets.token_bytes(91)))
            self.assertFalse(db.execute('SELECT enabled FROM mobster_operator_authority').fetchone()[0])
            with self.assertRaises(psycopg.errors.UniqueViolation), db.transaction():
                db.execute(sql,(other,secrets.token_bytes(32),secrets.token_bytes(64),uuid.uuid4(),secrets.token_bytes(91)))
            db.execute("""INSERT INTO mobster_auth_factor(factor_id,account_id,purpose,state,key_id,seed_nonce,seed_ciphertext,pending_expires_at,activated_at)
              VALUES (%s,%s,'operator','active','synthetic',%s,%s,clock_timestamp()+interval '1 minute',clock_timestamp())""",
                       (factor,account,secrets.token_bytes(12),secrets.token_bytes(36)))
            session_sql="""INSERT INTO mobster_operator_session(session_id,account_id,generation,device_id,factor_id,
                   access_sha256,refresh_sha256,absolute_expires_at,access_expires_at)
                   VALUES (%s,%s,1,%s,%s,%s,%s,statement_timestamp()+interval '8 hours',statement_timestamp()+interval '5 minutes')"""
            with self.assertRaises(psycopg.errors.ForeignKeyViolation), db.transaction():
                db.execute(session_sql,(session,other,device,factor,secrets.token_bytes(32),secrets.token_bytes(32)))
            db.execute(session_sql,(session,account,device,factor,secrets.token_bytes(32),secrets.token_bytes(32)))
            with self.assertRaises(psycopg.errors.CheckViolation), db.transaction():
                db.execute("UPDATE mobster_operator_session SET absolute_expires_at=created_at+interval '9 hours'")
            with self.assertRaises(psycopg.errors.CheckViolation), db.transaction():
                db.execute("""INSERT INTO mobster_operator_proof_challenge(challenge_sha256,account_id,generation,
                 device_id,kind,context_sha256,expires_at) VALUES (%s,%s,1,%s,'refresh',%s,statement_timestamp()+interval '1 minute')""",
                           (secrets.token_bytes(32),account,device,secrets.token_bytes(32)))
            db.rollback()

    def test_real_restricted_operator_login_requires_all_proofs(self):
        import base64
        import cbor2
        import json
        import psycopg
        from psycopg import sql
        from urllib.parse import parse_qs,urlsplit
        from cryptography.hazmat.primitives import hashes,serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from mobster.factor_crypto import FactorKeyring,_hotp
        from mobster.factor_store import FactorStore
        from mobster.operator_login import OperatorLogin
        from mobster.operator_proof import proof_message,token_digest,request_context
        from mobster.operator_sessions import OperatorSessions
        from mobster.operator_http import _audit_ready,_event,OperatorHttp
        from mobster import operator_appeals,operator_media
        from mobster.neon_object_storage import NeonObjectStorage
        from unittest.mock import Mock,patch
        import io,os,datetime as dt
        from backend.tests.test_native_accounts_postgres import TestAuthenticator,b64
        account,device=uuid.uuid4(),uuid.uuid4()
        recipient,appeal_id,notice_id,original_decision,original_case=(uuid.uuid4() for _ in range(5))
        media_asset,media_case,media_reporter=(uuid.uuid4() for _ in range(3))
        matched_asset,reference_id=(uuid.uuid4() for _ in range(2))
        role='operator_runtime_'+uuid.uuid4().hex
        password=secrets.token_urlsafe(32)
        rp='admin.mobster.online'
        origin='android:apk-key-hash:'+b64(secrets.token_bytes(32))
        authenticator=TestAuthenticator(origin=origin)
        authenticator.rp=rp
        authenticator.handle=b64(account.bytes)
        point=authenticator.key.public_key().public_numbers()
        cose=cbor2.dumps({1:2,3:-7,-1:1,-2:point.x.to_bytes(32,'big'),-3:point.y.to_bytes(32,'big')})
        key=ec.generate_private_key(ec.SECP256R1())
        der=key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
        factors=FactorStore(FactorKeyring({'test':secrets.token_bytes(32)},'test'))
        login=OperatorLogin(factors,rp_id=rp,origin=origin,consumer_rp_id='mobster.online',consumer_origins=('https://mobster.online',),deployment_ready=True)
        def cleanup():
            with self.db() as db:
                db.execute('DELETE FROM fluxhub_upload_session WHERE content_id IN (%s,%s)',(media_asset,matched_asset))
                db.execute('DELETE FROM content_item WHERE content_id IN (%s,%s)',(media_asset,matched_asset))
                db.execute('DELETE FROM mobster_resource_budget WHERE resource=ANY(%s)',(list(operator_media.RESOURCES),))
                db.execute('DELETE FROM mobster_operator_authority WHERE account_id=%s',(account,))
                db.execute('DELETE FROM fluxhub_account WHERE account_id IN (%s,%s,%s)',(account,recipient,media_reporter))
                db.execute(sql.SQL('DROP OWNED BY {}').format(sql.Identifier(role)))
                db.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role)))
        with self.db() as db:
            db.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEROLE NOBYPASSRLS PASSWORD {}').format(sql.Identifier(role),sql.Literal(password)))
            db.execute(sql.SQL('GRANT USAGE ON SCHEMA {} TO {}').format(sql.Identifier(self.schema),sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT ON mobster_operator_authority,fluxhub_passkey_credential,fluxhub_moderator TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT,UPDATE ON fluxhub_account TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT INSERT ON mobster_operator_audit TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT EXECUTE ON FUNCTION mobster_operator_appeal_page(uuid,bytea,text,int,uuid),mobster_operator_appeal_detail(uuid,bytea,uuid),mobster_operator_appeal_evidence(uuid,bytea,uuid,bytea),mobster_operator_appeal_prepare(uuid,bytea,uuid,bytea),mobster_operator_appeal_finish(uuid,bytea,uuid,bytea,uuid) TO {}').format(sql.Identifier(role)))

            db.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE,DELETE ON mobster_auth_factor,mobster_factor_challenge,mobster_factor_attempt_budget,mobster_factor_recovery_code,mobster_operator_credential_state,mobster_operator_session,mobster_operator_proof_challenge,mobster_operator_spent_refresh,mobster_operator_step_up TO {}').format(sql.Identifier(role)))
            db.execute('INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)',(account,'operator_'+account.hex[:15]))
            db.execute('INSERT INTO fluxhub_moderator(account_id,can_review_content) VALUES (%s,true)',(account,))
            binding=secrets.token_bytes(32)
            setup=factors.begin_initial_enrollment(db,account,'operator',binding,'synthetic')
            encoded=parse_qs(urlsplit(setup.setup_uri).query)['secret'][0]
            seed=base64.b32decode(encoded+'='*((-len(encoded))%8))
            last=db.execute('SELECT floor(extract(epoch FROM clock_timestamp())/30)::bigint').fetchone()[0]
            self.assertTrue(factors.verify(db,account,'operator','enroll',binding,setup.challenge,_hotp(seed,last-1)).accepted)
            db.execute("""INSERT INTO mobster_operator_authority(account_id,generation,enabled,rp_id,origin,
               credential_id,credential_public_key,device_id,device_public_key,change_ref)
               VALUES (%s,1,false,%s,%s,%s,%s,%s,%s,'synthetic test')""",(account,rp,origin,authenticator.id,cose,device,der))
            db.execute('INSERT INTO mobster_operator_credential_state(account_id,generation) VALUES (%s,1)',(account,))
            self.assertIsNone(login.authority(db))  # privileged owner isn't runtime
        self.addCleanup(cleanup)
        def runtime():
            return psycopg.connect(self.dsn,user=role,password=password,options='-c search_path='+self.schema+',public')
        with runtime() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM fluxhub_moderator WHERE account_id=%s AND active",(account,)).fetchone()[0],1)
            self.assertIsNone(login.authority(db))
        with self.db() as db:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege),db.transaction():
                db.execute("UPDATE mobster_operator_authority SET enabled=true WHERE account_id=%s",(account,))
            db.execute("INSERT INTO mobster_legacy_review_retirement(verified_owner_id,change_ref) VALUES (%s,'synthetic retirement')",(account,))
            db.execute("UPDATE mobster_operator_authority SET enabled=true WHERE account_id=%s",(account,))
        with runtime() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM fluxhub_moderator WHERE account_id=%s AND active",(account,)).fetchone()[0],0)
            self.assertEqual(db.execute("SELECT mobster_legacy_review_allowed()").fetchone(),(False,))
        def payload(challenge):
            return dict(challenge=challenge['challenge'],credential=authenticator.response(challenge,False),
              signature_der=key.sign(proof_message(account_id=account,generation=1,device_id=device,kind='login',
                 challenge=challenge['challenge'],context_sha256=base64.urlsafe_b64decode(challenge['contextSha256']+'=')),ec.ECDSA(hashes.SHA256())))
        with runtime() as db:
            self.assertIsNone(login.begin(db,uuid.uuid4()))
            challenge=login.begin(db,device)
            self.assertIsNotNone(challenge)
            self.assertIsNone(login.begin(db,device))
            first=payload(challenge)
            self.assertIsNone(login.complete(db,**(first|{'signature_der':b'wrong'}),code=_hotp(seed,last)))
            self.assertIsNone(login.complete(db,**first,code=_hotp(seed,last-1)))
            self.assertIsNone(login.complete(db,**first,code=_hotp(seed,last)))
        with runtime() as db:
            second=payload(login.begin(db,device))
            session=login.complete(db,**second,code=_hotp(seed,last))
            self.assertIsNotNone(session)
            self.assertEqual(session['audience'],'mobster-operator')
            self.assertEqual(db.execute('SELECT access_sha256 FROM mobster_operator_session').fetchone()[0],token_digest(session['accessToken']))
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_operator_session').fetchone()[0],1)
            self.assertIsNone(login.complete(db,**second,code=_hotp(seed,last)))
        sessions=OperatorSessions(login)
        # Synthetic recipient appeal; no real user data or media. Actual
        # signed device admission and TOTP step-up are used for scoped read.
        with self.db() as db:
            db.execute('INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)',(recipient,'appeal_fixture_'+recipient.hex[:10]))
            db.execute('''INSERT INTO mobster_operator_case_decision(decision_id,case_id,revision,actor_id,session_id,action,policy_code,effect)
              VALUES (%s,%s,1,%s,%s,'hold','spam','held')''',(original_decision,original_case,account,uuid.UUID(session['sessionId'])))
            db.execute('''INSERT INTO mobster_moderation_notice(notice_id,recipient_id,decision_id,subject_kind,subject_id,action,policy_code,effect)
              VALUES (%s,%s,%s,'content',%s,'hold','spam','held')''',(notice_id,recipient,original_decision,uuid.uuid4()))
            db.execute("SELECT set_config('mobster.viewer',%s,true)",(str(recipient),))
            db.execute('''INSERT INTO mobster_moderation_appeal(appeal_id,notice_id,recipient_id,reason,statement)
              VALUES (%s,%s,%s,'mistake','synthetic appeal private statement')''',(appeal_id,notice_id,recipient))
        evidence_target=('/v1/admin/appeals/'+str(appeal_id)+'/evidence').encode()
        evidence_body=b'{"expectedRevision":1,"purpose":"review_appeal_statement"}'
        changed_body=b'{"expectedRevision":2,"purpose":"review_appeal_statement"}'
        action=request_context('POST',evidence_target,evidence_body)
        changed=request_context('POST',evidence_target,changed_body)
        def sign_attempt(ch,kind):
            return key.sign(proof_message(account_id=account,generation=1,device_id=device,kind=kind,
                challenge=ch['challenge'],context_sha256=base64.urlsafe_b64decode(ch['contextSha256']+'='),
                session_id=uuid.UUID(ch['sessionId'])),ec.ECDSA(hashes.SHA256()))
        access,refresh=session['accessToken'],session['refreshToken']
        with runtime() as db:
            page_target=b'/v1/admin/appeals?state=submitted&limit=25'
            page_context=request_context('GET',page_target,b'')
            self.assertEqual(db.execute("SELECT mobster_operator_sql_context('GET',%s,%s)",(page_target.decode(),b'')).fetchone()[0],page_context)
            with self.assertRaises(psycopg.errors.InsufficientPrivilege),db.transaction():
                db.execute("SELECT * FROM mobster_operator_appeal_page(%s,%s,'submitted',25,NULL)",(uuid.UUID(session['sessionId']),token_digest(access)))
            page_ch=sessions.begin(db,token=access,kind='request',context_sha256=page_context)
            page_admission=sessions.authorize_request(db,token=access,challenge=page_ch['challenge'],signature_der=sign_attempt(page_ch,'request'),
                                        method='GET',raw_target=page_target,body=b'')
            page=operator_appeals.list_appeals(db,page_admission,state='submitted',limit=25,cursor=None)
            self.assertEqual([r['appealId'] for r in page['items']],[str(appeal_id)])
            self.assertNotIn('private statement',str(page))
            with self.assertRaises(psycopg.errors.InsufficientPrivilege),db.transaction():
                operator_appeals.list_appeals(db,page_admission,state='submitted',limit=24,cursor=None)
        with runtime() as db:
            self.assertIsNone(sessions.begin(db,token=secrets.token_urlsafe(32),kind='request',context_sha256=action))
            step=sessions.begin(db,token=access,kind='step_up',context_sha256=action)
            receipt=sessions.step_up(db,token=access,challenge=step['challenge'],signature_der=sign_attempt(step,'step_up'),
                 action_sha256=action,credential=authenticator.response(step,False),code=_hotp(seed,last+1))
            self.assertIsNotNone(receipt)
            # Request creation intentionally removes spent proof rows.
            # Complete the wrong-action trial BEFORE the final signed request:
            # production admits and consumes exactly one request in a transaction.
            req2=sessions.begin(db,token=access,kind='request',context_sha256=changed)
            wrong=sessions.authorize_request(db,token=access,challenge=req2['challenge'],signature_der=sign_attempt(req2,'request'),
                        method='POST',body=changed_body,raw_target=evidence_target)
            self.assertIsNotNone(wrong)
            self.assertFalse(sessions.consume_step_up(db,wrong,receipt['receipt']))
            with self.assertRaises(psycopg.errors.InsufficientPrivilege),db.transaction():
                operator_appeals.evidence(db,wrong,appeal_id,changed_body)
            req=sessions.begin(db,token=access,kind='request',context_sha256=action)
            signature=sign_attempt(req,'request')
            common=dict(token=access,challenge=req['challenge'],signature_der=signature,method='POST')
            self.assertIsNone(sessions.authorize_request(db,**common,raw_target=evidence_target,body=changed_body))
            admission=sessions.authorize_request(db,**common,raw_target=evidence_target,body=evidence_body)
            self.assertIsNotNone(admission)
            self.assertIsNone(sessions.authorize_request(db,**common,raw_target=evidence_target,body=evidence_body))
            self.assertTrue(sessions.consume_step_up(db,admission,receipt['receipt']))
            actual=operator_appeals.evidence(db,admission,appeal_id,evidence_body)
            self.assertEqual(actual['statement'],'synthetic appeal private statement')
            self.assertFalse(sessions.consume_step_up(db,admission,receipt['receipt']))
        with runtime() as db:
            # A fresh exact signed decision request plus a synthetic one-use
            # step-up fixture isolates SQL resolution from 30-second TOTP clock.
            # The preceding actual step-up/receipt verified the real crypto path.
            decision_target=('/v1/admin/appeals/'+str(appeal_id)+'/decisions').encode()
            data={'expectedRevision':1,'expectedCaseRevision':None,'action':'uphold','reasonCode':'policy_upheld'}
            raw=json.dumps(data,separators=(',',':')).encode()
            ctx=request_context('POST',decision_target,raw)
            ch=sessions.begin(db,token=access,kind='request',context_sha256=ctx)
            admitted=sessions.authorize_request(db,token=access,challenge=ch['challenge'],signature_der=sign_attempt(ch,'request'),
                method='POST',raw_target=decision_target,body=raw)
            fake_receipt=secrets.token_urlsafe(32)
            db.execute('''INSERT INTO mobster_operator_step_up(receipt_sha256,session_id,action_sha256,expires_at)
                VALUES (%s,%s,%s,statement_timestamp()+interval '1 minute')''',(token_digest(fake_receipt),admitted.session_id,ctx))
            self.assertTrue(sessions.consume_step_up(db,admitted,fake_receipt))
            outcome=operator_appeals.decide(db,admitted,appeal_id,raw,data)
            self.assertEqual(outcome['state'],'upheld')
            self.assertEqual(outcome['effect'],'subject_unavailable')

        # Actual isolated restricted-role HTTP path, cryptographically signed
        # request admission, synthetic one-use receipt, synthetic adapter body.
        # No provider call, real media, or live database is used.
        digest='a'*64
        version='sha256:'+digest+':'+'b'*32+':2026-12-30T00:00:00+00:00'
        with self.db() as db:
            db.execute(sql.SQL('GRANT SELECT ON mobster_operator_case,mobster_account_privacy,mobster_private_media_transition,fluxhub_upload_session,content_asset_rights_declaration,content_safety_assessment,mobster_post_comment TO {}').format(sql.Identifier(role)))
            # The existing content_item RLS policies (108 and 114) also
            # reference follow/block and selected avatar relations, even
            # for an ordinary public catalogue row. Model the existing
            # consumer runtime read prerequisites without bypassing RLS.
            db.execute(sql.SQL('GRANT SELECT ON account_follow,account_block,mobster_profile_avatar TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT,UPDATE ON content_item,mobster_content_report TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE ON mobster_operator_media_grant,mobster_operator_media_review,mobster_resource_budget,mobster_operator_case,mobster_operator_hold,mobster_moderation_notice,mobster_moderation_notice_outbox TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT INSERT ON mobster_operator_case_decision TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE,DELETE ON mobster_realtime_account_head,mobster_realtime_account_event TO {}').format(sql.Identifier(role)))
            # Media hold/release now changes publication eligibility. Match
            # the existing realtime trigger prerequisites for the runtime.
            db.execute(sql.SQL('GRANT SELECT ON mobster_realtime_producer_config TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE ON mobster_realtime_follower_pending TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT,INSERT ON mobster_publication_notice_job,mobster_notification TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT ON mobster_push_device,fluxhub_auth_session,mobster_notification_preference,fluxhub_auth_refresh_token TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT INSERT ON mobster_push_outbox TO {}').format(sql.Identifier(role)))
            db.execute('INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)',(media_reporter,'media_reporter_'+media_reporter.hex[:10]))
            db.execute("""INSERT INTO content_item(content_id,creator_account_id,source_type,media_type,mime_type,title,
              visibility,publication_state,published_at,rights_state,moderation_state,safety_state,availability_state)
              VALUES (%s,%s,'catalogue_asset','image','image/png','synthetic review','public','published',now(),'cleared','approved','clean','available')""",(media_asset,recipient))
            db.execute("""INSERT INTO fluxhub_upload_session(upload_id,creator_account_id,idempotency_key,request_digest,
              display_name,declared_mime_type,expected_size_bytes,visibility,storage_provider,storage_upload_id,
              storage_object_key,state,verified_sha256,detected_mime_type,actual_size_bytes,object_version,content_id,expires_at,finalized_at)
              VALUES (%s,%s,%s,%s,'synthetic.png','image/png',10,'public','neon_object_storage',%s,%s,'verified',%s,'image/png',10,%s,%s,now()+interval '1 day',now())""",
              (uuid.uuid4(),recipient,uuid.uuid4().hex,digest,uuid.uuid4().hex,'private/fluxhub/immutable/'+str(media_asset)+'/'+digest,digest,version,media_asset))
            db.execute("""INSERT INTO content_safety_assessment(assessment_id,content_id,sha256,scanner_name,scanner_version,verdict)
              VALUES(%s,%s,%s,'synthetic','1','clean')""",(uuid.uuid4(),media_asset,digest))
            db.execute("""INSERT INTO content_asset_rights_declaration(declaration_id,content_id,creator_account_id,declaration_version,
                rights_basis,statement_version,attested,idempotency_key,request_sha256,review_state,reviewed_at,reviewer_account_id)
                VALUES (%s,%s,%s,1,'owns','synthetic',true,%s,%s,'accepted',now(),%s)""",
                (uuid.uuid4(),media_asset,recipient,uuid.uuid4().hex,secrets.token_bytes(32),account))
            db.execute("INSERT INTO mobster_content_report(report_id,reporter_id,post_id,reason) VALUES (%s,%s,%s,'rights')",(media_case,media_reporter,media_asset))
        with runtime() as db:
            # Prove the role can read the actual public row through RLS
            # before attributing a gateway failure to operator admission.
            self.assertEqual(db.execute('SELECT content_id FROM content_item WHERE content_id=%s',(media_asset,)).fetchone(),(media_asset,))
        storage=object.__new__(NeonObjectStorage)
        storage.review_only=True;storage.bucket='synthetic'
        storage.get_object_version=Mock(return_value=version);storage.client=Mock()
        def synthetic_reply():
            return {'Body':io.BytesIO(b'abcd'),'ContentLength':4,'ContentRange':'bytes 2-5/10',
                'ETag':'"'+'b'*32+'"','LastModified':dt.datetime(2026,12,30,tzinfo=dt.timezone.utc),'ResponseMetadata':{'HTTPStatusCode':206}}
        storage.client.get_object.side_effect=lambda **_:synthetic_reply()
        # Production returns only a generic 503. In this disposable fixture,
        # preserve exception class/SQLSTATE (no data, credentials or SQL text)
        # so any remaining schema/permission error is diagnosable in CI.
        from contextlib import contextmanager
        gateway_errors=[]
        @contextmanager
        def checked_runtime():
            try:
                with runtime() as db:yield db
            except Exception as exc:
                gateway_errors.append((type(exc).__name__,getattr(exc,'sqlstate',None)))
                raise
        api=OperatorHttp(Mock(),checked_runtime,sessions,media_storage=storage)
        response_headers={}
        def signed_media(method,path,query='',payload=b'',with_stepup=False):
            raw_target=('/v1'+path+('?' + query if query else '')).encode()
            ctx=request_context(method,raw_target,payload)
            with runtime() as db:
                ch=sessions.begin(db,token=access,kind='request',context_sha256=ctx)
                self.assertIsNotNone(ch)
                receipt=None
                if with_stepup:
                    receipt=secrets.token_urlsafe(32)
                    db.execute("""INSERT INTO mobster_operator_step_up(receipt_sha256,session_id,action_sha256,expires_at)
                       VALUES (%s,%s,%s,statement_timestamp()+interval '1 minute')""",
                        (token_digest(receipt),uuid.UUID(session['sessionId']),ctx))
            env=dict(PATH_INFO=path,RAW_URI=raw_target.decode(),REQUEST_METHOD=method,QUERY_STRING=query,
                CONTENT_LENGTH=str(len(payload)),CONTENT_TYPE='application/json',HTTP_AUTHORIZATION='Operator '+access,
                HTTP_X_MOBSTER_OPERATOR_CHALLENGE=ch['challenge'],HTTP_X_MOBSTER_OPERATOR_SIGNATURE=b64(sign_attempt(ch,'request')),
                **{'wsgi.input':io.BytesIO(payload)})
            if receipt:env['HTTP_X_MOBSTER_OPERATOR_STEP_UP']=receipt
            start=Mock();response=api(env,start)
            try:body=b''.join(response)
            finally:
                if hasattr(response,'close'):response.close()
            response_headers.clear();response_headers.update(dict(start.call_args.args[1]))
            return start.call_args.args[0],body
        with patch.dict(os.environ,{'MOBSTER_OPERATOR_MEDIA_REVIEW_READY':'true',**{'MOBSTER_'+r.upper()+'_MONTHLY_BYTES':'100000' for r in operator_media.RESOURCES}}):
            p='/admin/cases/'+str(media_case)
            status,body=signed_media('POST',p+'/media-grant',payload=b'{"expectedRevision":0,"purpose":"review_reported_media"}',with_stepup=True)
            self.assertEqual(status,'200 OK',gateway_errors);grant=json.loads(body)['grantId']
            self.assertNotIn('private/fluxhub',body.decode())
            query=f'grant={grant}&first=2&last=5'
            self.assertEqual(signed_media('GET',p+'/media',query=query),('206 Partial Content',b'abcd'),gateway_errors)
            range_id=response_headers['X-Mobster-Review-Range-Id']
            # Receiving a bounded range alone cannot authorize a hold.
            decision=lambda rev,action:json.dumps({'expectedRevision':rev,'action':action,'policyCode':'rights'},separators=(',',':')).encode()
            self.assertEqual(signed_media('POST',p+'/decisions',payload=decision(0,'hold'),with_stepup=True)[0],'409 Conflict')
            confirmation=json.dumps({'expectedRevision':0,'grantId':grant,'rangeId':range_id,'purpose':'confirm_reviewed_media'},separators=(',',':')).encode()
            status,body=signed_media('POST',p+'/media-confirm',payload=confirmation,with_stepup=True)
            self.assertEqual(status,'200 OK');self.assertEqual(json.loads(body)['preparedBytes'],4)
            status,body=signed_media('POST',p+'/decisions',payload=decision(0,'hold'),with_stepup=True)
            self.assertEqual(status,'200 OK');self.assertEqual(json.loads(body)['effect'],'held')
            with self.db() as db:
                self.assertEqual(db.execute("SELECT moderation_state FROM content_item WHERE content_id=%s",(media_asset,)).fetchone()[0],'limited')
                self.assertEqual(db.execute("SELECT evidence_kind FROM mobster_operator_hold WHERE case_id=%s AND released_at IS NULL",(media_case,)).fetchone()[0],'media')
            status,body=signed_media('POST',p+'/decisions',payload=decision(1,'release'),with_stepup=True)
            self.assertEqual(status,'200 OK');self.assertEqual(json.loads(body)['effect'],'restored')
            # A different revision requires a new exact grant before more bytes.
            self.assertEqual(signed_media('GET',p+'/media',query=query)[0],'409 Conflict')
            status,body=signed_media('POST',p+'/media-grant',payload=b'{"expectedRevision":2,"purpose":"review_reported_media"}',with_stepup=True)
            self.assertEqual(status,'200 OK');second_grant=json.loads(body)['grantId']
            query=f'grant={second_grant}&first=2&last=5'
            def privacy_race(**_):
                with self.db() as change:
                    change.execute("UPDATE content_item SET visibility='private' WHERE content_id=%s",(media_asset,))
                return synthetic_reply()
            storage.client.get_object.side_effect=privacy_race
            status,body=signed_media('GET',p+'/media',query=query)
            self.assertEqual(status,'503 Service Unavailable');self.assertNotIn(b'abcd',body)
            self.assertEqual(signed_media('GET',p+'/media',query=query)[0],'404 Not Found')
            self.assertEqual(storage.client.get_object.call_count,2)
        with self.db() as db:
            rows=db.execute("SELECT event_type,outcome,media_range_id FROM mobster_operator_audit WHERE starts_with(event_type,%s) AND actor_id=%s ORDER BY occurred_at",('case_media_',account)).fetchall()
            self.assertEqual([(x[0],x[1]) for x in rows],[('case_media_grant','success'),('case_media_range_reserved','success'),('case_media_range_ready','success'),
                ('case_media_review_confirmed','success'),('case_media_range_reserved','denied'),('case_media_grant','success'),
                ('case_media_range_reserved','success'),('case_media_range_ready','denied'),('case_media_range_reserved','denied')])
            self.assertEqual(rows[1][2],rows[2][2]);self.assertEqual(rows[2][2],rows[3][2]);self.assertEqual(rows[6][2],rows[7][2])
            self.assertNotEqual(rows[1][2],rows[6][2])
            self.assertEqual(db.execute("SELECT reserved_bytes,prepared_bytes FROM mobster_operator_media_grant WHERE grant_id=%s",(uuid.UUID(grant),)).fetchone(),(4,4))
            self.assertEqual(db.execute("SELECT reserved_bytes,prepared_bytes FROM mobster_operator_media_grant WHERE grant_id=%s",(uuid.UUID(second_grant),)).fetchone(),(4,0))
            self.assertEqual(dict(db.execute("SELECT resource,used_bytes FROM mobster_resource_budget WHERE resource=ANY(%s)",(list(operator_media.RESOURCES),)).fetchall()),{
                operator_media.RESOURCES[0]:8,operator_media.RESOURCES[1]:8,operator_media.RESOURCES[2]:4})

        # Exact candidate is synthetic independently accepted public upload.
        # No bytes are fetched, and neither decision changes content or rights.
        with self.db() as db:
            db.execute(sql.SQL('GRANT EXECUTE ON FUNCTION mobster_operator_candidate_detail(uuid,bytea,uuid,uuid),mobster_operator_candidate_review_write(uuid,bytea,uuid,uuid,bytea) TO {}').format(sql.Identifier(role)))
            db.execute("UPDATE content_item SET visibility='public' WHERE content_id=%s",(media_asset,))
            db.execute("""INSERT INTO mobster_rights_reference(reference_id,content_id,declaration_id,source_sha256,
              source_version,media_type,territory,valid_from,valid_until,proof_sha256,state,revision)
              SELECT %s,%s,declaration_id,%s,%s,'image','WORLD',CURRENT_DATE-1,CURRENT_DATE+10,%s,'approved',2
              FROM content_asset_rights_declaration WHERE content_id=%s""",(reference_id,media_asset,digest,version,secrets.token_bytes(32),media_asset))
            db.execute("""INSERT INTO content_item(content_id,creator_account_id,source_type,media_type,mime_type,title,
              visibility,publication_state,published_at,rights_state,moderation_state,safety_state,availability_state)
              VALUES (%s,%s,'catalogue_asset','image','image/png','synthetic candidate','public','published',now(),'cleared','approved','clean','available')""",(matched_asset,media_reporter))
            db.execute("""INSERT INTO fluxhub_upload_session(upload_id,creator_account_id,idempotency_key,request_digest,
              display_name,declared_mime_type,expected_size_bytes,visibility,storage_provider,storage_upload_id,
              storage_object_key,state,verified_sha256,detected_mime_type,actual_size_bytes,object_version,content_id,expires_at,finalized_at)
              VALUES (%s,%s,%s,%s,'synthetic.png','image/png',10,'public','neon_object_storage',%s,%s,'verified',%s,'image/png',10,%s,%s,now()+interval '1 day',now())""",
              (uuid.uuid4(),media_reporter,uuid.uuid4().hex,digest,uuid.uuid4().hex,'private/fluxhub/immutable/'+str(matched_asset)+'/'+digest,digest,version,matched_asset))
            db.execute("""INSERT INTO content_safety_assessment(assessment_id,content_id,sha256,scanner_name,scanner_version,verdict)
              VALUES(%s,%s,%s,'synthetic','1','clean')""",(uuid.uuid4(),matched_asset,digest))
        path='/admin/references/'+str(reference_id)+'/matches/'+str(matched_asset)
        data=b'{"expectedRevision":0,"expectedReferenceRevision":2,"action":"needs_rights_evidence","reasonCode":"license_scope_unknown"}'
        with patch.dict(os.environ,{'MOBSTER_OPERATOR_RIGHTS_CANDIDATE_READY':'true'}):
            status,body=signed_media('GET',path)
            self.assertEqual(status,'200 OK');self.assertEqual(json.loads(body)['state'],'pending')
            self.assertNotIn('candidateVersion',json.loads(body))
            self.assertEqual(signed_media('POST',path+'/review',payload=data)[0],'401 Unauthorized')
            status,body=signed_media('POST',path+'/review',payload=data,with_stepup=True)
            self.assertEqual(status,'200 OK');self.assertEqual(json.loads(body)['state'],'needs_rights_evidence')
            self.assertEqual(signed_media('POST',path+'/review',payload=data,with_stepup=True)[0],'409 Conflict')
            with self.db() as db:
                self.assertEqual(db.execute('SELECT moderation_state,rights_state,publication_state FROM content_item WHERE content_id=%s',(matched_asset,)).fetchone(),('approved','cleared','published'))
                db.execute("UPDATE content_item SET visibility='private' WHERE content_id=%s",(matched_asset,))
            self.assertEqual(signed_media('GET',path)[0],'404 Not Found')
        with runtime() as db:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege),db.transaction():
                db.execute("DELETE FROM mobster_operator_candidate_review")

        # Same real signed operator fixture: claimant's own native bearer
        # submits a synthetic digest/statement; only separate proof-bound
        # human review can read evidence and record triage. No takedown.
        claim_session=uuid.uuid4();claim_access=secrets.token_bytes(32);claim_binding=uuid.uuid4()
        with self.db() as db:
            db.execute(sql.SQL('GRANT EXECUTE ON FUNCTION mobster_rights_claim_submit(bytea,uuid,uuid,bigint,text,bytea,boolean),mobster_rights_claim_list(bytea,uuid),mobster_rights_claim_withdraw(bytea,uuid,bigint),mobster_operator_claim_list(uuid,bytea,uuid),mobster_operator_claim_detail(uuid,bytea,uuid),mobster_operator_claim_evidence(uuid,bytea,uuid,bytea),mobster_operator_claim_decide(uuid,bytea,uuid,bytea) TO {}').format(sql.Identifier(role)))
            db.execute("UPDATE content_item SET visibility='public' WHERE content_id=%s",(matched_asset,))
            db.execute("INSERT INTO fluxhub_auth_session(session_id,account_id,access_token_sha256,access_expires_at,device_label) VALUES (%s,%s,%s,now()+interval '10 minutes','synthetic claimant')",
                (claim_session,recipient,claim_access))
            db.execute(sql.SQL('GRANT EXECUTE ON FUNCTION mobster_status_push_destination(bytea,uuid,uuid) TO {}').format(sql.Identifier(role)))
            registration='synthetic-'+claim_binding.hex
            db.execute("INSERT INTO fluxhub_auth_refresh_token(token_sha256,session_id,family_id,expires_at) VALUES (%s,%s,%s,now()+interval '1 hour')",(secrets.token_bytes(32),claim_session,uuid.uuid4()))
            db.execute("INSERT INTO mobster_push_device(session_id,binding_id,registration_token,registration_sha256) VALUES (%s,%s,%s,%s)",
                (claim_session,claim_binding,registration,__import__('hashlib').sha256(registration.encode()).digest()))

        with runtime() as db:
            claim=db.execute("SELECT mobster_rights_claim_submit(%s,%s,%s,2,%s,%s,true)",(claim_access,reference_id,matched_asset,'synthetic confidential claim statement',secrets.token_bytes(32))).fetchone()[0]
            claim_id=uuid.UUID(claim['claimId'])
        claim_path='/admin/rights-claims/'+str(claim_id)
        evidence_body=b'{"expectedClaimRevision":1,"expectedReviewRevision":0,"purpose":"review_claim_statement"}'
        decision_body=b'{"expectedClaimRevision":1,"expectedReviewRevision":0,"action":"needs_documentation","reasonCode":"document_digest_only"}'
        with patch.dict(os.environ,{'MOBSTER_OPERATOR_CLAIM_REVIEW_READY':'true'}):
            status,body=signed_media('GET','/admin/rights-claims')
            self.assertEqual(status,'200 OK')
            self.assertNotIn('confidential claim',body.decode())
            self.assertIn(str(claim_id),body.decode())
            self.assertEqual(signed_media('POST',claim_path+'/actions',payload=decision_body,with_stepup=True)[0],'409 Conflict')
            self.assertEqual(signed_media('POST',claim_path+'/evidence',payload=evidence_body)[0],'401 Unauthorized')
            status,body=signed_media('POST',claim_path+'/evidence',payload=evidence_body,with_stepup=True)
            self.assertEqual(status,'200 OK');self.assertEqual(json.loads(body)['statement'],'synthetic confidential claim statement')
            status,body=signed_media('POST',claim_path+'/actions',payload=decision_body,with_stepup=True)
            self.assertEqual(status,'200 OK');self.assertEqual(json.loads(body)['reviewState'],'needs_documentation')
            with self.db() as db:
                event=db.execute("""SELECT e.event_id FROM mobster_status_push_event e JOIN mobster_operator_claim_event c ON c.event_id=e.source_event_id
                    WHERE c.claim_id=%s AND e.recipient_id=%s""",(claim_id,recipient)).fetchone()[0]
                self.assertEqual(db.execute("SELECT binding_id FROM mobster_status_push_job WHERE event_id=%s",(event,)).fetchone()[0],claim_binding)
                self.assertEqual(db.execute("SELECT route_kind FROM mobster_status_push_event WHERE source_event_id=%s",(appeal_id,)).fetchone()[0],'account_status')
            with runtime() as db:
                self.assertEqual(db.execute("SELECT mobster_status_push_destination(%s,%s,%s)",(claim_access,event,claim_binding)).fetchone()[0],{'destination':'rights_claims'})
                self.assertIsNone(db.execute("SELECT mobster_status_push_destination(%s,%s,%s)",(claim_access,event,uuid.uuid4())).fetchone()[0])

            self.assertEqual(signed_media('POST',claim_path+'/actions',payload=decision_body,with_stepup=True)[0],'409 Conflict')
            with runtime() as db:
                own=db.execute('SELECT mobster_rights_claim_list(%s,NULL)',(claim_access,)).fetchone()[0]
                self.assertEqual(own['items'][0]['reviewState'],'needs_documentation')
                self.assertNotIn('statement',own['items'][0])
                self.assertEqual(db.execute('SELECT mobster_rights_claim_withdraw(%s,%s,1)',(claim_access,claim_id)).fetchone()[0]['reviewState'],'withdrawn')
                self.assertIsNone(db.execute("SELECT mobster_status_push_destination(%s,%s,%s)",(claim_access,event,claim_binding)).fetchone()[0])

            self.assertEqual(signed_media('GET',claim_path)[0],'404 Not Found')
        with self.db() as db:
            self.assertEqual(db.execute('SELECT moderation_state,rights_state,publication_state FROM content_item WHERE content_id=%s',(matched_asset,)).fetchone(),('approved','cleared','published'))
            db.execute("UPDATE fluxhub_auth_session SET revoked_at=clock_timestamp() WHERE session_id=%s",(claim_session,))
        with runtime() as db:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege),db.transaction():
                db.execute('SELECT statement FROM mobster_rights_claim')
            with self.assertRaises(psycopg.errors.InsufficientPrivilege),db.transaction():
                db.execute('DELETE FROM mobster_operator_claim_event')

        # Exact scoped account lookup/revocation on a synthetic consumer
        # account. The definer only returns coarse metadata and requires the
        # same-transaction signed/step-up proof; no credential read or reset.
        consumer_session=uuid.uuid4()
        username='appeal_fixture_'+recipient.hex[:10]
        with self.db() as db:
            db.execute(sql.SQL('GRANT EXECUTE ON FUNCTION mobster_operator_account_lookup(uuid,bytea,text),mobster_operator_account_detail(uuid,bytea,uuid),mobster_operator_account_revoke_sessions(uuid,bytea,uuid,bytea) TO {}').format(sql.Identifier(role)))
            db.execute("INSERT INTO fluxhub_auth_session(session_id,account_id,access_token_sha256,access_expires_at,device_label) VALUES (%s,%s,%s,now()+interval '10 minutes','synthetic confidential device')",
                (consumer_session,recipient,secrets.token_bytes(32)))
        with runtime() as db:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege),db.transaction():
                db.execute('SELECT mobster_operator_account_detail(%s,%s,%s)',(uuid.UUID(session['sessionId']),token_digest(access),recipient))
        with patch.dict(os.environ,{'MOBSTER_OPERATOR_ACCOUNT_SECURITY_READY':'true'}):
            status,body=signed_media('GET','/admin/accounts',query='username='+username)
            self.assertEqual(status,'200 OK');result=json.loads(body)
            self.assertEqual(result['accountId'],str(recipient))
            self.assertEqual(result['unrevokedSessions'],1)
            self.assertNotIn('confidential device',body.decode());self.assertNotIn('sessionId',result)
            action_body=b'{"expectedRevision":0,"reasonCode":"reported_compromise","action":"revoke_consumer_sessions"}'
            path='/admin/accounts/'+str(recipient)+'/session-revocation'
            self.assertEqual(signed_media('POST',path,payload=action_body)[0],'401 Unauthorized')
            status,body=signed_media('POST',path,payload=action_body,with_stepup=True)
            self.assertEqual(status,'200 OK');self.assertEqual(json.loads(body)['sessionsRevoked'],1)
            self.assertEqual(signed_media('POST',path,payload=action_body,with_stepup=True)[0],'409 Conflict')
        with self.db() as db:
            self.assertIsNotNone(db.execute("SELECT revoked_at FROM fluxhub_auth_session WHERE session_id=%s",(consumer_session,)).fetchone()[0])
            self.assertEqual(db.execute("SELECT account_status FROM fluxhub_account WHERE account_id=%s",(recipient,)).fetchone()[0],'active')
            self.assertEqual(db.execute("SELECT reason_code,sessions_revoked FROM mobster_operator_account_security_event WHERE target_account_id=%s",(recipient,)).fetchone(),('reported_compromise',1))
        with runtime() as db:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege),db.transaction():
                db.execute("DELETE FROM mobster_operator_account_security_event")

        with runtime() as db:
            r=sessions.begin(db,token=refresh,kind='refresh')
            rotated=sessions.rotate(db,token=refresh,challenge=r['challenge'],signature_der=sign_attempt(r,'refresh'))
            self.assertIsNotNone(rotated)
            self.assertNotEqual(rotated['accessToken'],access)
            self.assertIsNone(sessions.begin(db,token=access,kind='request',context_sha256=action))
            r2=sessions.begin(db,token=refresh,kind='refresh')
            self.assertIsNone(sessions.rotate(db,token=refresh,challenge=r2['challenge'],signature_der=b'bad'))
            self.assertIsNotNone(sessions.begin(db,token=rotated['accessToken'],kind='request',context_sha256=action))
            self.assertIsNone(sessions.rotate(db,token=refresh,challenge=r2['challenge'],signature_der=sign_attempt(r2,'refresh')))
            self.assertIsNone(sessions.begin(db,token=rotated['accessToken'],kind='request',context_sha256=action))
        with runtime() as db:
            self.assertTrue(_audit_ready(db))
            _event(db,'login_verify',session)
            with self.assertRaises(psycopg.errors.InsufficientPrivilege),db.transaction():
                db.execute("DELETE FROM mobster_operator_audit")
        with self.db() as db:
            self.assertFalse(_audit_ready(db))
            event=db.execute("SELECT actor_id,event_type,outcome FROM mobster_operator_audit WHERE event_type='login_verify' AND actor_id=%s",(account,)).fetchone()
            self.assertEqual(event,(account,'login_verify','success'))
            with self.assertRaises(psycopg.errors.RaiseException),db.transaction():
                db.execute("TRUNCATE mobster_operator_audit")
            db.execute(sql.SQL('GRANT UPDATE(outcome) ON mobster_operator_audit TO {}').format(sql.Identifier(role)))
        with runtime() as db:
            self.assertFalse(_audit_ready(db))
        with self.db() as db:
            db.execute(sql.SQL('GRANT UPDATE(enabled) ON mobster_operator_authority TO {}').format(sql.Identifier(role)))
        with runtime() as db:
            self.assertIsNone(login.authority(db))
        with self.db() as db:
            db.execute("UPDATE mobster_operator_authority SET enabled=false WHERE account_id=%s",(account,))
        with runtime() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM fluxhub_moderator WHERE account_id=%s",(account,)).fetchone()[0],0)
        # Cleanup runs after the test and removes all synthetic credentials.

    def test_offline_provisioning_and_recovery_only_affect_operator(self):
        import json
        from cryptography.hazmat.primitives import hashes,serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from mobster.factor_crypto import FactorKeyring,_hotp
        from mobster.operator_provisioning import prepare_registration,verify_registration_bundle,enrollment_message,authenticator_setup,provision_disabled,recovery_lock
        from backend.tests.test_native_accounts_postgres import TestAuthenticator,b64
        owner,device=uuid.uuid4(),uuid.uuid4()
        origin='android:apk-key-hash:'+b64(secrets.token_bytes(32))
        key=ec.generate_private_key(ec.SECP256R1())
        der=key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
        bundle=prepare_registration(owner,device,der,origin,1,consumer_rp='mobster.online',consumer_origins=('https://mobster.online',))
        auth=TestAuthenticator(origin=origin);auth.rp='admin.mobster.online'
        response=json.dumps(auth.response({'publicKey':bundle.public_key},True))
        signed=key.sign(enrollment_message(bundle,response),ec.ECDSA(hashes.SHA256()))
        verified=verify_registration_bundle(bundle,response,signed)
        self.assertIsNotNone(verified)
        seed,_=authenticator_setup()
        ring=FactorKeyring({'test':secrets.token_bytes(32)},'test')
        with self.db() as db:
            db.execute('INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)',(owner,'op_fixture_'+owner.hex[:12]))
            db.execute("INSERT INTO fluxhub_auth_session(session_id,account_id,access_token_sha256,access_expires_at) VALUES (%s,%s,%s,clock_timestamp()+interval '1 hour')",
                 (uuid.uuid4(),owner,secrets.token_bytes(32)))
            now=db.execute("SELECT floor(extract(epoch FROM clock_timestamp())/30)::bigint").fetchone()[0]
            result=provision_disabled(db,verified,ring,seed,_hotp(seed,now),'synthetic proof')
            self.assertEqual(result,{'provisioned':True,'enabled':False,'generation':1})
            with self.assertRaises(PermissionError),db.transaction():
                provision_disabled(db,verified,ring,seed,_hotp(seed,now),'duplicate')
            self.assertEqual(db.execute("SELECT enabled FROM mobster_operator_authority").fetchone(),(False,))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_auth_factor WHERE purpose='operator'").fetchone(),(1,))
            result=recovery_lock(db,owner,'synthetic recovery')
            self.assertEqual(result,{'enabled':False,'generation':2})
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_auth_factor WHERE purpose='operator'").fetchone(),(0,))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_operator_credential_state").fetchone(),(0,))
            self.assertEqual(db.execute("SELECT count(*) FROM fluxhub_auth_session WHERE account_id=%s AND revoked_at IS NULL",(owner,)).fetchone(),(1,))
            self.assertEqual(db.execute("SELECT event_type FROM mobster_operator_audit WHERE offline_subject_id=%s ORDER BY occurred_at",(owner,)).fetchall(),
                [('owner_provisioned',),('owner_recovery_locked',)])
            with self.assertRaises(PermissionError),db.transaction():
                provision_disabled(db,verified,ring,seed,_hotp(seed,now),'stale generation')
            db.rollback()

    def test_operator_routines_use_trusted_namespace_even_with_temp_objects(self):
        from pathlib import Path
        import re
        migration=Path(__file__).resolve().parents[1]/'migrations'/'146_trusted_operator_routine_namespaces.sql'
        reviewed=re.findall(r"(?m)^  '(mobster_[a-z_]+)'[,]?$",migration.read_text())
        self.assertEqual(len(reviewed),53)
        with self.db() as db:
            # The existing retirement gate must read its own schema even when
            # a same-named temporary relation exists in this session.
            before=db.execute("SELECT mobster_legacy_review_retired(),mobster_legacy_review_allowed()").fetchone()
            db.execute("CREATE TEMP TABLE mobster_legacy_review_retirement(singleton boolean) ON COMMIT DROP")
            if not before[0]:
                db.execute("INSERT INTO pg_temp.mobster_legacy_review_retirement VALUES(true)")
            else:
                self.assertTrue(before[0])
            after=db.execute("SELECT mobster_legacy_review_retired(),mobster_legacy_review_allowed()").fetchone()
            self.assertEqual(after,before)
            routines=db.execute("""SELECT p.proname,p.proconfig FROM pg_catalog.pg_proc p
                JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
                WHERE n.nspname=%s AND p.proname=ANY(%s)""",(self.schema,reviewed)).fetchall()
            self.assertEqual(len(routines),53)
            for name,config in routines:
                self.assertIn('search_path=pg_catalog, '+self.schema+', pg_temp',config,name)
            db.rollback()

    def test_external_comment_report_overview_is_count_only(self):
        from mobster import operator_dashboard as dashboard
        author, reporter, target, comment, report = (uuid.uuid4() for _ in range(5))
        with self.db() as db:
            for aid in (author,reporter):
                db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)",
                           (aid,'overview_'+aid.hex[:12]))
            db.execute("INSERT INTO mobster_discussion_target(target_id,external_key) VALUES(%s,%s)",(target,'fixture:'+target.hex))
            db.execute("""INSERT INTO mobster_post_comment(comment_id,post_id,author_id,body,state)
               VALUES(%s,%s,%s,'synthetic private report evidence','approved')""",(comment,target,author))
            db.execute("""INSERT INTO mobster_content_report(report_id,reporter_id,post_id,comment_id,reason)
               VALUES(%s,%s,%s,%s,'spam')""",(report,reporter,target,comment))
            summary=dashboard.overview(db)
            self.assertEqual(summary['metrics']['externalCommentReports']['value'],1)
            self.assertEqual(summary['metrics']['retainedStoryReports']['status'],'observed')
            self.assertEqual(summary['metrics']['liveChatPendingMessages']['status'],'observed')
            self.assertNotIn(str(reporter),str(summary))
            self.assertNotIn(str(comment),str(summary))
            self.assertNotIn('synthetic private report evidence',str(summary))
            db.rollback()

    def test_operator_case_projection_and_bounded_overview(self):
        from unittest.mock import Mock
        from mobster import operator_dashboard as dash
        reviewer,reporter,author=uuid.uuid4(),uuid.uuid4(),uuid.uuid4()
        public,private,own=(uuid.uuid4() for _ in range(3))
        case_id,hidden,conflict=(uuid.uuid4() for _ in range(3))
        with self.db() as db:
            for a in (reviewer,reporter,author):
                db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)",
                           (a,'case_'+a.hex[:12]))
            for target,creator,visibility in ((public,author,'public'),(private,author,'private'),(own,reviewer,'public')):
                db.execute("""INSERT INTO content_item(content_id,creator_account_id,source_type,media_type,title,
                     body_text,visibility,publication_state,published_at,rights_state,moderation_state,safety_state,availability_state)
                  VALUES (%s,%s,'catalogue_asset','video','synthetic title','sensitive fixture',%s,
                    'published',now(),'cleared','approved','clean','available')""",(target,creator,visibility))
            for rid,target in ((case_id,public),(hidden,private),(conflict,own)):
                db.execute("INSERT INTO mobster_content_report(report_id,reporter_id,post_id,reason) VALUES (%s,%s,%s,'rights')",
                           (rid,reporter,target))
            admission=Mock(account_id=reviewer)
            listing=dash.list_cases(db,admission,state='pending',limit=25,cursor=None)
            self.assertEqual([item['caseId'] for item in listing['items']],[str(case_id)])
            self.assertNotIn('synthetic title',str(listing));self.assertNotIn('sensitive fixture',str(listing))
            self.assertIsNone(dash.case_detail(db,admission,hidden))
            self.assertIsNone(dash.case_detail(db,admission,conflict))
            self.assertEqual(dash.case_detail(db,admission,case_id)['contentId'],str(public))
            db.execute("INSERT INTO mobster_operator_case(case_id,priority,triage_state) VALUES (%s,'high','in_review')",(case_id,))
            self.assertEqual(dash.case_detail(db,admission,case_id)['revision'],1)
            self.assertEqual(dash.case_detail(db,admission,case_id)['priority'],'high')
            summary=dash.overview(db)
            self.assertEqual(summary['metrics']['contentReports']['value'],3)
            self.assertEqual(summary['databaseTransferQuota']['status'],'unknown')
            self.assertEqual(dash.health(db)['database'],'reachable')
            db.rollback()

    def test_operations_aggregate_real_role_and_unavailable_sources(self):
        import psycopg
        from psycopg import sql
        from mobster import operator_operations as ops
        from unittest.mock import patch
        role='operator_ops_runtime_'+uuid.uuid4().hex
        password=secrets.token_urlsafe(32)
        key=secrets.token_hex(32)
        def cleanup():
            with self.db() as db:
                db.execute("DELETE FROM api_rate_limit_bucket WHERE bucket_key=%s",(key,))
                db.execute(sql.SQL('DROP OWNED BY {}').format(sql.Identifier(role)))
                db.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role)))
        with self.db() as db:
            db.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEROLE NOBYPASSRLS PASSWORD {}').format(sql.Identifier(role),sql.Literal(password)))
            db.execute(sql.SQL('GRANT USAGE ON SCHEMA {} TO {}').format(sql.Identifier(self.schema),sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT ON api_rate_limit_bucket,mobster_resource_budget TO {}').format(sql.Identifier(role)))
            db.execute("INSERT INTO api_rate_limit_bucket(bucket_key,window_start,request_count) VALUES (%s,0,1)",(key,))
        self.addCleanup(cleanup)
        def runtime():
            return psycopg.connect(self.dsn,user=role,password=password,options='-c search_path='+self.schema+',public')
        with runtime() as db,patch.object(ops,'limit',return_value=100):
            snapshot=ops.snapshot(db)
            self.assertEqual(snapshot['queues']['recentRateBuckets']['status'],'observed')
            self.assertGreaterEqual(snapshot['queues']['recentRateBuckets']['count'],1)
            self.assertEqual(snapshot['queues']['uploadReady']['status'],'unknown')
            self.assertEqual(snapshot['appReservations']['story_ingress']['status'],'observed')
            self.assertEqual(snapshot['providerQuota']['status'],'unknown')
            self.assertNotIn(key,str(snapshot))
        with self.db() as db:
            db.execute(sql.SQL('GRANT SELECT ON fluxhub_upload_outbox,mobster_publication_notice_job,mobster_push_outbox,mobster_moderation_notice_outbox,mobster_video_watch_job TO {}').format(sql.Identifier(role)))
        with runtime() as db:
            snapshot=ops.snapshot(db)
            self.assertTrue(all(value['status']=='observed' for value in snapshot['queues'].values()))
            self.assertNotIn(key,str(snapshot))

    def test_rate_limit_saturates_under_concurrent_denials(self):
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import Mock,patch
        from mobster.rate_limit import DatabaseRateLimitMiddleware
        identity=secrets.token_hex(32)
        limiter=DatabaseRateLimitMiddleware(Mock(),self.db,b'x'*32)
        limiter._cleanup_due=Mock(return_value=False)
        try:
            with patch('mobster.rate_limit.time.time',return_value=121):
                with ThreadPoolExecutor(max_workers=6) as pool:
                    results=list(pool.map(lambda _:limiter._consume_many([(identity,5,60)]),range(24)))
                self.assertEqual(sum(result[0] for result in results),5)
                self.assertEqual(limiter._consume_many([(identity,5,60)]),(False,59))
            with self.db() as db:
                self.assertEqual(db.execute("SELECT request_count FROM api_rate_limit_bucket WHERE bucket_key=%s AND window_start=120",(identity,)).fetchone()[0],5)
            with patch('mobster.rate_limit.time.time',return_value=181):
                self.assertEqual(limiter._consume_many([(identity,5,60)]),(True,59))
            with self.db() as db:
                self.assertEqual(db.execute("SELECT request_count FROM api_rate_limit_bucket WHERE bucket_key=%s ORDER BY window_start",(identity,)).fetchall(),[(5,),(1,)])
        finally:
            with self.db() as db:
                db.execute("DELETE FROM api_rate_limit_bucket WHERE bucket_key=%s",(identity,))

    def test_restricted_case_evidence_hold_release_and_notice_are_atomic(self):
        import psycopg
        from psycopg import sql
        from unittest.mock import Mock
        from mobster import operator_cases as cases
        owner,author,reporter,device,factor,session,content,report=(uuid.uuid4() for _ in range(8))
        author_session,reporter_session,author_binding,reporter_binding=(uuid.uuid4() for _ in range(4))
        author_bearer=secrets.token_urlsafe(32)
        role='operator_case_runtime_'+uuid.uuid4().hex
        password=secrets.token_urlsafe(32)
        def cleanup():
            with self.db() as db:
                db.execute('DELETE FROM content_item WHERE content_id=%s',(content,))
                db.execute('DELETE FROM mobster_operator_authority WHERE account_id=%s',(owner,))
                db.execute('DELETE FROM fluxhub_account WHERE account_id IN (%s,%s,%s)',(owner,author,reporter))
                db.execute(sql.SQL('DROP OWNED BY {}').format(sql.Identifier(role)))
                db.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role)))
        with self.db() as db:
            db.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEROLE NOBYPASSRLS PASSWORD {}').format(sql.Identifier(role),sql.Literal(password)))
            db.execute(sql.SQL('GRANT USAGE ON SCHEMA {} TO {}').format(sql.Identifier(self.schema),sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT ON fluxhub_account,account_follow,account_block,mobster_account_privacy,social_post,mobster_profile_avatar,fluxhub_upload_session,content_asset_rights_declaration TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT,UPDATE ON content_item,mobster_post_comment,mobster_content_report TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE ON mobster_operator_case,mobster_operator_hold,mobster_operator_evidence_review,mobster_moderation_notice,mobster_moderation_notice_outbox,mobster_moderation_appeal TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT INSERT ON mobster_operator_case_decision TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT ON mobster_moderation_appeal_resolution TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE,DELETE ON mobster_realtime_account_head,mobster_realtime_account_event TO {}').format(sql.Identifier(role)))
            # Existing realtime publication triggers run under the runtime
            # role, even when follow fan-out is disabled. Give only the
            # existing config read and bounded invalidation queue privileges.
            db.execute(sql.SQL('GRANT SELECT ON mobster_realtime_producer_config TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE ON mobster_realtime_follower_pending TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT,INSERT ON mobster_publication_notice_job,mobster_notification TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT ON mobster_push_device,fluxhub_auth_session,mobster_notification_preference,fluxhub_auth_refresh_token TO {}').format(sql.Identifier(role)))
            # Consumer session assurance (migration 123) is SECURITY INVOKER.
            # The synthetic delivery role needs only its four predicate
            # columns, never factor secrets or any factor mutations.
            db.execute(sql.SQL('GRANT SELECT (account_id,purpose,state,factor_id) ON mobster_auth_factor TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT INSERT ON mobster_push_outbox TO {}').format(sql.Identifier(role)))
            for a in (owner,author,reporter):
                db.execute('INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)',(a,'case_actor_'+a.hex[:12]))
            import hashlib
            db.execute(sql.SQL('GRANT SELECT,UPDATE,DELETE ON mobster_moderation_push_job TO {}').format(sql.Identifier(role)))
            for target,consumer_session,binding,bearer in ((author,author_session,author_binding,author_bearer),
                    (reporter,reporter_session,reporter_binding,secrets.token_urlsafe(32))):
                registration='synthetic-'+binding.hex
                db.execute("INSERT INTO fluxhub_auth_session(session_id,account_id,access_token_sha256,access_expires_at,device_label) VALUES (%s,%s,%s,now()+interval '10 minutes','synthetic')",
                           (consumer_session,target,hashlib.sha256(bearer.encode()).digest()))
                db.execute("INSERT INTO fluxhub_auth_refresh_token(token_sha256,session_id,family_id,expires_at) VALUES (%s,%s,%s,now()+interval '1 hour')",
                           (secrets.token_bytes(32),consumer_session,uuid.uuid4()))
                db.execute("INSERT INTO mobster_push_device(session_id,binding_id,registration_token,registration_sha256) VALUES (%s,%s,%s,%s)",
                           (consumer_session,binding,registration,hashlib.sha256(registration.encode()).digest()))
            db.execute("""INSERT INTO mobster_operator_authority(account_id,generation,enabled,rp_id,origin,credential_id,
              credential_public_key,device_id,device_public_key,change_ref) VALUES (%s,1,false,'admin.mobster.online','synthetic',%s,%s,%s,%s,'synthetic')""",
                 (owner,secrets.token_bytes(32),secrets.token_bytes(64),device,secrets.token_bytes(91)))
            db.execute("""INSERT INTO mobster_auth_factor(factor_id,account_id,purpose,state,key_id,seed_nonce,seed_ciphertext,pending_expires_at,activated_at)
                VALUES (%s,%s,'operator','active','synthetic',%s,%s,clock_timestamp()+interval '1 minute',clock_timestamp())""",
                       (factor,owner,secrets.token_bytes(12),secrets.token_bytes(36)))
            db.execute("""INSERT INTO mobster_operator_session(session_id,account_id,generation,device_id,factor_id,access_sha256,refresh_sha256,
                absolute_expires_at,access_expires_at) VALUES (%s,%s,1,%s,%s,%s,%s,statement_timestamp()+interval '8 hours',statement_timestamp()+interval '5 minutes')""",
                (session,owner,device,factor,secrets.token_bytes(32),secrets.token_bytes(32)))
            db.execute("""INSERT INTO content_item(content_id,creator_account_id,source_type,media_type,title,body_text,
              visibility,publication_state,published_at,rights_state,moderation_state,safety_state,availability_state)
              VALUES (%s,%s,'social_post','text','fixture title','synthetic public text','public','published',now(),'cleared','approved','clean','available')""",(content,author))
            db.execute("""INSERT INTO social_post(post_id,creator_account_id,post_type,body_text,visibility)
                   VALUES (%s,%s,'text','synthetic public text','public')""",(content,author))
            db.execute("INSERT INTO mobster_content_report(report_id,reporter_id,post_id,reason) VALUES (%s,%s,%s,'spam')",(report,reporter,content))
        self.addCleanup(cleanup)
        admission=Mock(account_id=owner,session_id=session)
        def runtime():
            return psycopg.connect(self.dsn,user=role,password=password,options='-c search_path='+self.schema+',public')
        with runtime() as db:
            with self.assertRaises(cases.CaseConflict),db.transaction():
                cases.decide(db,admission,report,expected=0,action='hold',policy='spam')
            triage=cases.triage(db,admission,report,expected=0,priority='high',triage_state='in_review')
            self.assertEqual(triage['revision'],1)
            evidence=cases.evidence(db,admission,report,expected=1)
            self.assertEqual(evidence['text'],'synthetic public text')
        with self.db() as db:
            db.execute("UPDATE social_post SET body_text='changed public text' WHERE post_id=%s",(content,))
        with runtime() as db:
            with self.assertRaises(cases.CaseConflict),db.transaction():
                cases.decide(db,admission,report,expected=1,action='hold',policy='spam')
            cases.evidence(db,admission,report,expected=1)
            decision=cases.decide(db,admission,report,expected=1,action='hold',policy='spam')
            self.assertEqual(decision['effect'],'held')
            self.assertEqual(decision['revision'],2)
            self.assertTrue(decision['noticeQueued'])
            self.assertEqual(db.execute('SELECT moderation_state FROM content_item WHERE content_id=%s',(content,)).fetchone(),('limited',))
            with self.assertRaises(psycopg.errors.InsufficientPrivilege),db.transaction():
                db.execute("UPDATE content_item SET moderation_state='approved' WHERE content_id=%s",(content,))
            self.assertEqual(cases.decide(db,admission,report,expected=2,action='release',policy='spam')['effect'],'restored')
            self.assertEqual(db.execute('SELECT moderation_state FROM content_item WHERE content_id=%s',(content,)).fetchone(),('approved',))
            cases.evidence(db,admission,report,expected=3)
            self.assertEqual(cases.decide(db,admission,report,expected=3,action='hold',policy='spam')['effect'],'held')
        with self.db() as db:
            db.execute("UPDATE content_item SET rights_state='restricted',updated_at=clock_timestamp() WHERE content_id=%s",(content,))
        with runtime() as db:
            self.assertEqual(cases.decide(db,admission,report,expected=4,action='release',policy='spam')['effect'],'released_not_restored')
            self.assertEqual(db.execute('SELECT moderation_state,rights_state FROM content_item WHERE content_id=%s',(content,)).fetchone(),('limited','restricted'))
            db.execute("SELECT set_config('mobster.viewer',%s,true)",(str(author),))
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_moderation_notice WHERE recipient_id=%s',(author,)).fetchone()[0],4)
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_moderation_notice_outbox').fetchone()[0],4)
            from mobster.consumer_moderation import list_notices,submit_appeal,withdraw
            notices=list_notices(db,author,25,None)
            self.assertEqual(len(notices['items']),4)
            self.assertEqual(sum(item['appealEligible'] for item in notices['items']),2)
            from mobster import moderation_push
            from mobster.push_outbox import Job
            from mobster.consumer_moderation import ConsumerModerationHttp
            jobs=db.execute('SELECT notice_id,binding_id,recipient_id FROM mobster_moderation_push_job WHERE recipient_id=%s',(author,)).fetchall()
            self.assertEqual(len(jobs),4)
            self.assertTrue(all(j[1:]==(author_binding,author) for j in jobs))
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_moderation_push_job WHERE recipient_id=%s',(reporter,)).fetchone()[0],0)
            notice=jobs[0][0];lease=uuid.uuid4()
            db.execute("UPDATE mobster_moderation_push_job SET lease_id=%s,lease_until=now()+interval '60 seconds',attempts=1 WHERE notice_id=%s",
                       (lease,notice))
            job=Job(str(notice),str(author_binding),str(author),str(lease),1)
            self.assertFalse(db.execute("SELECT has_column_privilege(current_user,'mobster_auth_factor','seed_ciphertext','SELECT')").fetchone()[0])
            self.assertEqual(moderation_push.authorized_token(db,job),'synthetic-'+author_binding.hex)
            http=ConsumerModerationHttp(Mock(),Mock(),True)
            self.assertEqual(http._push_status(db,author,author_bearer,notice,'bindingId='+str(author_binding)),{'unread':True})
            self.assertIsNone(http._push_status(db,author,author_bearer,notice,'bindingId='+str(reporter_binding)))
            db.execute("UPDATE mobster_moderation_notice SET read_at=clock_timestamp() WHERE notice_id=%s",(notice,))
            self.assertIsNone(moderation_push.authorized_token(db,job))
            self.assertIsNone(http._push_status(db,author,author_bearer,notice,'bindingId='+str(author_binding)))
            self.assertFalse(moderation_push.finish(db,job,'accepted'))
            self.assertEqual(db.execute('SELECT outcome FROM mobster_moderation_push_job WHERE notice_id=%s',(notice,)).fetchone()[0],'suppressed')
            # Test another exact leased notification and record provider acceptance only.
            second=jobs[1][0]
            db.execute("UPDATE mobster_moderation_push_job SET lease_id=%s,lease_until=now()+interval '60 seconds',attempts=1 WHERE notice_id=%s",(lease,second))
            self.assertTrue(moderation_push.finish(db,Job(str(second),str(author_binding),str(author),str(lease),1),'accepted'))
            moderation_push.reconcile(db)
            self.assertEqual(db.execute('SELECT state FROM mobster_moderation_notice_outbox WHERE notice_id=%s',(second,)).fetchone()[0],'accepted')
            adverse=uuid.UUID(next(item['noticeId'] for item in notices['items'] if item['action']=='hold'))
            self.assertIsNone(submit_appeal(db,reporter,adverse,{'reason':'mistake','statement':'synthetic appeal'}))
            appeal=submit_appeal(db,author,adverse,{'reason':'mistake','statement':'synthetic appeal'})
            self.assertEqual(appeal['state'],'submitted')
            self.assertFalse(next(item['appealEligible'] for item in list_notices(db,author,25,None)['items'] if item['noticeId']==str(adverse)))
            self.assertEqual(submit_appeal(db,author,adverse,{'reason':'mistake','statement':'duplicate'}),appeal)
            self.assertEqual(withdraw(db,author,adverse,{'expectedRevision':1})['state'],'withdrawn')
            self.assertEqual(db.execute('SELECT moderation_state,rights_state FROM content_item WHERE content_id=%s',(content,)).fetchone(),('limited','restricted'))

        with self.db() as db:
            with self.assertRaises(psycopg.errors.RaiseException),db.transaction():
                db.execute("DELETE FROM mobster_operator_case_decision WHERE case_id=%s",(report,))

    def test_authorized_exact_reference_candidate_never_auto_removes(self):
        import datetime as dt
        import psycopg
        from psycopg import sql
        from unittest.mock import Mock
        from mobster import operator_rights as rights
        owner,creator,other,reviewer,source,candidate,declaration=(uuid.uuid4() for _ in range(7))
        creator_session,other_session=(uuid.uuid4() for _ in range(2))
        claim_access,other_access=secrets.token_bytes(32),secrets.token_bytes(32)
        claim_id=None

        role='operator_rights_runtime_'+uuid.uuid4().hex
        password=secrets.token_urlsafe(32)
        digest=secrets.token_hex(32)
        def cleanup():
            with self.db() as db:
                db.execute('DELETE FROM fluxhub_upload_session WHERE content_id IN (%s,%s)',(source,candidate))
                db.execute('DELETE FROM content_item WHERE content_id IN (%s,%s)',(source,candidate))
                db.execute('DELETE FROM fluxhub_account WHERE account_id IN (%s,%s,%s,%s)',(owner,creator,other,reviewer))
                db.execute(sql.SQL('DROP OWNED BY {}').format(sql.Identifier(role)))
                db.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role)))
        with self.db() as db:
            db.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEROLE NOBYPASSRLS PASSWORD {}').format(sql.Identifier(role),sql.Literal(password)))
            db.execute(sql.SQL('GRANT USAGE ON SCHEMA {} TO {}').format(sql.Identifier(self.schema),sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT ON fluxhub_account,account_follow,account_block,mobster_account_privacy,mobster_profile_avatar,content_safety_assessment TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT,UPDATE ON content_item,fluxhub_upload_session,content_asset_rights_declaration TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE ON mobster_rights_reference TO {}').format(sql.Identifier(role)))
            db.execute(sql.SQL('GRANT INSERT ON mobster_operator_rights_event TO {}').format(sql.Identifier(role)))
            for aid in (owner,creator,other,reviewer):
                db.execute('INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)',(aid,'rights_'+aid.hex[:12]))
            db.execute(sql.SQL('GRANT EXECUTE ON FUNCTION mobster_rights_claim_refs(bytea,uuid),mobster_rights_claim_candidates(bytea,uuid,uuid),mobster_rights_claim_list(bytea,uuid),mobster_rights_claim_submit(bytea,uuid,uuid,bigint,text,bytea,boolean),mobster_rights_claim_withdraw(bytea,uuid,bigint),mobster_rights_claim_expire() TO {}').format(sql.Identifier(role)))
            for aid,sid,digest_access in ((creator,creator_session,claim_access),(other,other_session,other_access)):
                db.execute("INSERT INTO fluxhub_auth_session(session_id,account_id,access_token_sha256,access_expires_at,device_label) VALUES (%s,%s,%s,now()+interval '10 minutes','synthetic claimant')",(sid,aid,digest_access))
            for aid,author in ((source,creator),(candidate,other)):
                db.execute("""INSERT INTO content_item(content_id,creator_account_id,media_type,mime_type,title,
                  visibility,publication_state,rights_state,moderation_state,safety_state,availability_state,published_at)
                  VALUES(%s,%s,'video','video/mp4','synthetic fixture','public','published','cleared','approved','clean','available',now())""",(aid,author))
                db.execute("""INSERT INTO fluxhub_upload_session(upload_id,creator_account_id,idempotency_key,request_digest,
                  display_name,declared_mime_type,expected_size_bytes,visibility,storage_provider,storage_upload_id,
                  storage_object_key,state,verified_sha256,detected_mime_type,actual_size_bytes,object_version,content_id,
                  expires_at,finalized_at)
                  VALUES(%s,%s,%s,%s,'fixture.mp4','video/mp4',10,'public','fixture',%s,%s,'verified',%s,'video/mp4',10,%s,%s,
                  now()+interval '1 day',now())""",(uuid.uuid4(),author,uuid.uuid4().hex,digest,uuid.uuid4().hex,
                  'private/fluxhub/immutable/'+str(aid)+'/'+digest,digest,'sha256:'+digest+':fixture',aid))
                db.execute("""INSERT INTO content_safety_assessment(assessment_id,content_id,sha256,scanner_name,scanner_version,verdict)
                   VALUES(%s,%s,%s,'synthetic scanner','1','clean')""",(uuid.uuid4(),aid,digest))
            db.execute("""INSERT INTO content_asset_rights_declaration(declaration_id,content_id,creator_account_id,declaration_version,
                rights_basis,statement_version,attested,idempotency_key,request_sha256,review_state,reviewed_at,reviewer_account_id)
               VALUES (%s,%s,%s,1,'owns','synthetic',true,%s,%s,'accepted',now(),%s)""",
                       (declaration,source,creator,uuid.uuid4().hex,secrets.token_bytes(32),reviewer))
        self.addCleanup(cleanup)
        admission=Mock(account_id=owner,session_id=uuid.uuid4())
        def runtime():
            return psycopg.connect(self.dsn,user=role,password=password,options='-c search_path='+self.schema+',public')
        today=dt.datetime.now(dt.timezone.utc).date()
        with runtime() as db:
            result=rights.register(db,admission,content_id=source,declaration_id=declaration,
              territory='WORLD',valid_from=today-dt.timedelta(days=1),valid_until=today+dt.timedelta(days=10),proof_digest=secrets.token_bytes(32))
            identifier=uuid.UUID(result['referenceId'])
            self.assertEqual(result['state'],'pending')
            with self.assertRaises(rights.CaseConflict),db.transaction():
                rights.matches(db,admission,identifier,limit=25,cursor=None)
            self.assertEqual(rights.change(db,admission,identifier,expected=1,action='approve')['state'],'approved')
            match=rights.matches(db,admission,identifier,limit=25,cursor=None)
            self.assertEqual(match['status'],'candidate_only')
            self.assertEqual([item['contentId'] for item in match['items']],[str(candidate)])
            self.assertEqual(db.execute('SELECT moderation_state,publication_state FROM content_item WHERE content_id=%s',(candidate,)).fetchone(),('approved','published'))
            # Actual claimant-only SQL intake: exact public verified candidate,
            # no operator spoof, no direct claim-table access, no takedown.
            refs=db.execute("SELECT mobster_rights_claim_refs(%s,NULL)",(claim_access,)).fetchone()[0]
            self.assertEqual([r['referenceId'] for r in refs['items']],[str(identifier)])
            candidates=db.execute("SELECT mobster_rights_claim_candidates(%s,%s,NULL)",(claim_access,identifier)).fetchone()[0]
            self.assertEqual([r['contentId'] for r in candidates['items']],[str(candidate)])
            self.assertIsNone(db.execute("SELECT mobster_rights_claim_candidates(%s,%s,NULL)",(other_access,identifier)).fetchone()[0])
            evidence=secrets.token_bytes(32)
            sql_submit="SELECT mobster_rights_claim_submit(%s,%s,%s,%s,%s,%s,%s)"
            self.assertIsNone(db.execute(sql_submit,(other_access,identifier,candidate,2,'synthetic assertion',evidence,True)).fetchone()[0])
            self.assertTrue(db.execute(sql_submit,(claim_access,identifier,candidate,1,'synthetic assertion',evidence,True)).fetchone()[0]['conflict'])
            claim=db.execute(sql_submit,(claim_access,identifier,candidate,2,'synthetic assertion',evidence,True)).fetchone()[0]
            claim_id=uuid.UUID(claim['claimId'])
            self.assertEqual(claim['state'],'submitted')
            self.assertEqual(claim['status'],'claim_only')
            self.assertNotIn('statement',claim)
            self.assertEqual(db.execute(sql_submit,(claim_access,identifier,candidate,2,'synthetic assertion',evidence,True)).fetchone()[0],claim)
            self.assertEqual(db.execute("SELECT mobster_rights_claim_list(%s,NULL)",(other_access,)).fetchone()[0]['items'],[])
            with self.assertRaises(psycopg.errors.InsufficientPrivilege),db.transaction():
                db.execute("SELECT statement FROM mobster_rights_claim")
            self.assertIsNone(db.execute("SELECT mobster_rights_claim_withdraw(%s,%s,1)",(other_access,claim_id)).fetchone()[0])
            self.assertEqual(db.execute("SELECT mobster_rights_claim_withdraw(%s,%s,1)",(claim_access,claim_id)).fetchone()[0]['state'],'withdrawn')
            self.assertTrue(db.execute("SELECT mobster_rights_claim_withdraw(%s,%s,1)",(claim_access,claim_id)).fetchone()[0]['conflict'])
            self.assertEqual(rights.change(db,admission,identifier,expected=2,action='retire')['state'],'retired')
            with self.assertRaises(rights.CaseConflict),db.transaction():
                rights.matches(db,admission,identifier,limit=25,cursor=None)
        with self.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_content_report WHERE post_id=%s",(candidate,)).fetchone()[0],0)
            self.assertEqual(db.execute("SELECT moderation_state,publication_state FROM content_item WHERE content_id=%s",(candidate,)).fetchone(),('approved','published'))
            db.execute("UPDATE mobster_rights_claim SET expires_at=clock_timestamp()-interval '1 minute' WHERE claim_id=%s",(claim_id,))
        with runtime() as db:
            self.assertEqual(db.execute("SELECT mobster_rights_claim_list(%s,NULL)",(claim_access,)).fetchone()[0]['items'],[])
            self.assertGreaterEqual(db.execute("SELECT mobster_rights_claim_expire()").fetchone()[0],1)
        # Real isolated SQL fixture for the narrower media source projector.
        # No storage/network call or actual media is involved.
        from mobster import operator_media as media
        with self.db() as db,db.cursor() as cur:
            db.execute("UPDATE fluxhub_upload_session SET storage_provider='neon_object_storage',object_version=%s WHERE content_id=%s",
                       ('sha256:'+digest+':'+'b'*32+':2026-12-30T00:00:00Z',source))
            case=Mock(content_id=source,subject=creator,comment_id=None,source_type='catalogue_asset',media_type='video',
                     publication_state='published',moderation_state='approved',safety_state='clean',rights_state='cleared',availability_state='available')
            verified=media.snapshot(cur,case)
            self.assertEqual(verified.content_id,source)
            self.assertEqual(verified.size,10)
            db.execute("UPDATE content_item SET visibility='private' WHERE content_id=%s",(source,))
            with self.assertRaises(media.CaseConflict):
                media.snapshot(cur,case)
            db.rollback()
