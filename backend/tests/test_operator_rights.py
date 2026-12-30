import datetime as dt
import secrets,uuid,unittest
from unittest.mock import Mock,MagicMock,patch
from backend.tests import test_operator_http as http_tests
from mobster import operator_rights as rights


class OperatorRightsTests(unittest.TestCase):
    def test_reference_requires_existing_asset_and_separate_rights_evidence_shape(self):
        data={'contentId':str(uuid.uuid4()),'declarationId':str(uuid.uuid4()),'territory':'WORLD',
              'validFrom':'2027-01-01','validUntil':'2028-01-01','proofSha256':'a'*64}
        parsed=rights.register_input(data)
        self.assertEqual(parsed['valid_from'],dt.date(2027,1,1))
        self.assertEqual(parsed['proof_digest'],b'\xaa'*32)
        for bad in ({'proofSha256':'fake'},{'territory':'<any>'},{'validUntil':'2040-01-01'},{'contentId':'external URL'}):
            with self.assertRaises((ValueError,AttributeError)):rights.register_input(data|bad)
        self.assertNotIn('url',parsed)
        self.assertEqual(rights.query_input('state=approved&limit=10')['state'],'approved')
        for bad in ('state=all','limit=51','cursor=bad','limit=1&limit=2','url=x'):
            with self.assertRaises(ValueError):rights.query_input(bad)

    def test_no_candidate_without_current_verified_reference(self):
        db=MagicMock();cur=db.cursor.return_value.__enter__.return_value
        identifier=uuid.uuid4()
        cur.fetchone.side_effect=[(uuid.uuid4(),uuid.uuid4(),'a'*64,'sha256:fixture','video','pending',dt.date(2026,1,1),dt.date(2028,1,1)),(dt.date(2027,1,1),)]
        with self.assertRaises(rights.CaseConflict):
            rights.matches(db,Mock(),identifier,limit=25,cursor=None)
        self.assertEqual(cur.execute.call_count,2)

    def test_reference_mutation_checks_immutable_event_before_source(self):
        db=MagicMock();cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=(False,)
        with self.assertRaises(RuntimeError):
            rights.register(db,Mock(),content_id=uuid.uuid4(),declaration_id=uuid.uuid4(),territory='WORLD',
                valid_from=dt.date(2027,1,1),valid_until=dt.date(2028,1,1),proof_digest=b'x'*32)
        self.assertEqual(cur.execute.call_count,1)


class OperatorRightsHttpTests(unittest.TestCase):
    setUp=http_tests.OperatorHttpTests.setUp
    call=http_tests.OperatorHttpTests.call
    def test_rights_register_requires_stepup_and_matches_signed_read_has_no_action(self):
        self.sessions.authorize_request.return_value=Mock(account_id=uuid.uuid4(),session_id=uuid.uuid4())
        self.sessions.consume_step_up.return_value=False
        identifier=uuid.uuid4()
        headers={'HTTP_X_MOBSTER_OPERATOR_SIGNATURE':'c3ludGhldGlj','HTTP_X_MOBSTER_OPERATOR_CHALLENGE':'synthetic',
                 'HTTP_X_MOBSTER_OPERATOR_STEP_UP':secrets.token_urlsafe(32)}
        data={'contentId':str(uuid.uuid4()),'declarationId':str(uuid.uuid4()),'territory':'WORLD',
              'validFrom':'2027-01-01','validUntil':'2028-01-01','proofSha256':'a'*64}
        with patch('mobster.operator_rights.register',return_value={'referenceId':str(identifier)}) as register:
            self.assertEqual(self.call('/admin/references',payload=data,authorization='Operator '+self.token,**headers)[0],'401 Unauthorized')
            register.assert_not_called()
            self.sessions.consume_step_up.return_value=True
            self.assertEqual(self.call('/admin/references',payload=data,authorization='Operator '+self.token,**headers)[0],'200 OK')
            self.assertEqual(self.cur.execute.call_args.args[1][-2],identifier)
        with patch('mobster.operator_rights.matches',return_value={'referenceId':str(identifier),'status':'candidate_only','items':[]}) as matches:
            path='/admin/references/'+str(identifier)+'/matches'
            status,response=self.call(path,method='GET',authorization='Operator '+self.token,**(headers|{'RAW_URI':'/v1'+path+'?limit=10','QUERY_STRING':'limit=10'}))
            self.assertEqual(status,'200 OK');self.assertEqual(response['status'],'candidate_only')
            self.assertEqual(matches.call_args.kwargs['limit'],10)
