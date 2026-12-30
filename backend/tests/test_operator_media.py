import uuid
from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock,MagicMock,patch
from mobster import operator_media as media
from mobster.operator_cases import CaseConflict,CaseUnavailable


class MediaGrantTests(TestCase):
    def setUp(self):
        self.db=MagicMock();self.cur=self.db.cursor.return_value.__enter__.return_value
        self.owner,self.session,self.case_id,self.asset,self.grant=(uuid.uuid4() for _ in range(5))
        self.admission=Mock(account_id=self.owner,session_id=self.session)
        self.case=Mock(case_id=self.case_id,content_id=self.asset,subject=uuid.uuid4(),comment_id=None,
          source_type='catalogue_asset',media_type='video',publication_state='published',moderation_state='approved',
          safety_state='clean',rights_state='cleared',availability_state='available',report_state='pending',revision=1)
        digest='a'*64
        self.verified=media.Snapshot(self.asset,'video','video/mp4',1024,digest,
          'private/fluxhub/immutable/'+str(self.asset)+'/'+digest,'sha256:'+digest+':'+'b'*32+':2026-12-30T00:00:00Z',
          uuid.uuid4(),uuid.uuid4())

    def test_canonical_range_and_exact_review_reason(self):
        self.assertEqual(media.range_input(f'grant={self.grant}&first=0&last=1023'),(self.grant,0,1023))
        for query in (f'grant={self.grant}&first=00&last=2',f'grant={self.grant}&first=3&last=2',
                      f'grant={self.grant}&first=0&last={media.MAX_RANGE}',f'grant={self.grant}&first=0&last=2&download=true'):
            with self.assertRaises(ValueError):media.range_input(query)
        self.assertEqual(media.issue_input({'expectedRevision':1,'purpose':'review_reported_media'}),1)
        with self.assertRaises(ValueError):media.issue_input({'expectedRevision':1,'purpose':'download'})

    def test_snapshot_fails_closed_for_private_external_or_unverified(self):
        row=(self.verified.media_type,self.verified.mime_type,self.verified.size,self.verified.sha256,
             self.verified.storage_key,self.verified.version,self.verified.declaration_id,self.verified.assessment_id)
        self.cur.fetchone.return_value=row
        with patch.object(media,'protected_author',return_value=False):
            self.assertEqual(media.snapshot(self.cur,self.case),self.verified)
            sql=self.cur.execute.call_args.args[0]
            for required in ("ci.visibility='public'","u.storage_provider='neon_object_storage'","d.review_state='accepted'","s.verdict='clean'"):
                self.assertIn(required,sql)
            for field,value in (('source_type','external'),('rights_state','pending'),('safety_state','quarantined'),('comment_id',uuid.uuid4())):
                before=getattr(self.case,field);setattr(self.case,field,value)
                with self.assertRaises(CaseConflict):media.snapshot(self.cur,self.case)
                setattr(self.case,field,before)
            self.cur.fetchone.return_value=row[:4]+('untrusted/key',)+row[5:]
            with self.assertRaises(CaseConflict):media.snapshot(self.cur,self.case)
        with patch.object(media,'protected_author',return_value=True):
            with self.assertRaises(CaseConflict):media.snapshot(self.cur,self.case)

    def test_issue_never_returns_raw_key_or_url_and_default_off(self):
        with patch.object(media,'configured',return_value=False):
            with self.assertRaises(CaseUnavailable):media.issue(self.db,self.admission,self.case_id,1)
        with patch.object(media,'configured',return_value=True),patch.object(media,'_lock_case',return_value=self.case),patch.object(media,'snapshot',return_value=self.verified):
            result=media.issue(self.db,self.admission,self.case_id,1)
            self.assertNotIn('url',result);self.assertNotIn(self.verified.storage_key,str(result))
            self.assertEqual(result['grantByteLimit'],media.MAX_GRANT)
            self.assertEqual(result['revision'],1)
            self.assertEqual(self.cur.execute.call_args.args[1][-1],self.verified.digest)

    def test_reserve_exact_identity_and_charge_before_any_io(self):
        row=(1,self.asset,self.verified.digest,0)
        with patch.object(media,'configured',return_value=True),patch.object(media,'_lock_case',return_value=self.case),patch.object(media,'snapshot',return_value=self.verified),patch.object(media,'_grant',return_value=row),patch.object(media,'charge') as charge:
            self.cur.fetchone.return_value=(self.grant,)
            ticket=media.reserve(self.db,self.admission,self.case_id,self.grant,0,99)
            self.assertEqual(ticket.length,100)
            self.assertEqual(charge.call_args_list[0].args[1:],(media.RESOURCES[0],100))
            self.assertEqual(charge.call_args_list[-1].args[1:],(media.RESOURCES[2],2))
            self.assertNotIn(self.verified.storage_key,repr(ticket))
        # Replacement object version changes the snapshot digest.
        with patch.object(media,'configured',return_value=True),patch.object(media,'_lock_case',return_value=self.case),patch.object(media,'snapshot',return_value=replace(self.verified,version='different')),patch.object(media,'_grant',return_value=row),patch.object(media,'charge') as charge:
            with self.assertRaises(CaseConflict):media.reserve(self.db,self.admission,self.case_id,self.grant,0,99)
            charge.assert_not_called()

    def test_expired_or_exhausted_grant_never_reserves(self):
        row=(1,self.asset,self.verified.digest,media.MAX_GRANT)
        with patch.object(media,'configured',return_value=True),patch.object(media,'_lock_case',return_value=self.case),patch.object(media,'snapshot',return_value=self.verified),patch.object(media,'_grant',return_value=row),patch.object(media,'charge') as charge:
            with self.assertRaises(CaseConflict):media.reserve(self.db,self.admission,self.case_id,self.grant,0,0)
            charge.assert_not_called()
        with patch.object(media,'configured',return_value=True):
            self.cur.fetchone.return_value=None
            with self.assertRaises(CaseUnavailable):media.reserve(self.db,self.admission,self.case_id,self.grant,0,0)

    def test_revalidate_requires_same_active_session_and_snapshot(self):
        sessions=Mock()
        authority=Mock(account_id=self.admission.account_id,generation=self.admission.generation,
                       device_id=self.admission.device_id,factor_id=self.admission.factor_id)
        sessions._locked_authority.return_value=authority
        sessions._session.return_value=(self.session,b'access',b'refresh')
        ticket=media.ReadTicket(self.grant,self.case_id,1,self.verified,0,99)
        row=(1,self.asset,self.verified.digest,100)
        with patch.object(media,'configured',return_value=True),patch.object(media,'_lock_case',return_value=self.case),patch.object(media,'snapshot',return_value=self.verified),patch.object(media,'_grant',return_value=row):
            self.assertTrue(media.revalidate(self.db,sessions,self.admission,ticket))
            sessions._session.return_value=(uuid.uuid4(),b'other',b'refresh')
            self.assertFalse(media.revalidate(self.db,sessions,self.admission,ticket))

    def test_confirmation_needs_current_prepared_range_and_snapshot(self):
        rid=uuid.uuid4()
        payload={'expectedRevision':1,'grantId':str(self.grant),'rangeId':str(rid),'purpose':'confirm_reviewed_media'}
        self.assertEqual(media.confirm_input(payload),(1,self.grant,rid))
        with self.assertRaises(ValueError):media.confirm_input(payload|{'purpose':'download'})
        with patch.object(media,'configured',return_value=True),patch.object(media,'_lock_case',return_value=self.case),patch.object(media,'snapshot',return_value=self.verified):
            self.cur.fetchone.return_value=None
            with self.assertRaises(CaseConflict):media.confirm(self.db,self.admission,self.case_id,1,self.grant,rid)
            self.cur.fetchone.side_effect=[(self.verified.digest,100),(self.case_id,)]
            result=media.confirm(self.db,self.admission,self.case_id,1,self.grant,rid)
            self.assertEqual(result['preparedBytes'],100)
            self.assertNotIn('url',result)
            self.cur.fetchone.side_effect=[(b'x'*32,100)]
            with self.assertRaises(CaseConflict):media.confirm(self.db,self.admission,self.case_id,1,self.grant,rid)

    def test_prepared_range_cannot_be_marked_twice_beyond_reservation(self):
        ticket=media.ReadTicket(self.grant,self.case_id,1,self.verified,0,99)
        self.cur.fetchone.return_value=(self.grant,)
        media.mark_ready(self.db,self.admission,ticket)
        self.assertIn('prepared_bytes<=reserved_bytes-%s',self.cur.execute.call_args.args[0])
        self.cur.fetchone.return_value=None
        with self.assertRaises(CaseConflict):media.mark_ready(self.db,self.admission,ticket)

    def test_media_decision_requires_fresh_confirmed_exact_digest(self):
        from mobster import operator_cases
        with patch.object(media,'configured',return_value=True),patch.object(media,'snapshot',return_value=self.verified):
            self.cur.fetchone.return_value=None
            with self.assertRaises(CaseConflict):operator_cases._reviewed(self.cur,self.case,self.admission)
            self.cur.fetchone.return_value=(1,)
            self.assertEqual(operator_cases._reviewed(self.cur,self.case,self.admission),(self.verified.digest,'media'))
            self.assertIn('r.expires_at>clock_timestamp()',self.cur.execute.call_args.args[0])
