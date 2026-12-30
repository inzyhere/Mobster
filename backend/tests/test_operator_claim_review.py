import uuid
from unittest import TestCase
from unittest.mock import Mock,patch,MagicMock
from mobster import operator_claim_review as claims
from mobster.operator_cases import CaseConflict,CaseUnavailable
import test_operator_http as http_tests

class RightsClaimReviewTests(TestCase):
    def test_only_bounded_triage_actions(self):
        body={'expectedClaimRevision':1,'expectedReviewRevision':0,'action':'needs_documentation','reasonCode':'document_digest_only'}
        claims.action_input(body,'rights_claim_decision')
        for bad in (dict(body,action='remove'),dict(body,reasonCode='authorized_use'),dict(body,expectedClaimRevision=0),dict(body,expectedReviewRevision=True)):
            with self.assertRaises(ValueError):claims.action_input(bad,'rights_claim_decision')
        claims.action_input({'expectedClaimRevision':1,'expectedReviewRevision':0,'purpose':'review_claim_statement'},'rights_claim_evidence')
        with self.assertRaises(ValueError):claims.query('after=bad')
    def test_narrow_definer_calls(self):
        db=MagicMock();cur=db.cursor.return_value.__enter__.return_value
        admission=Mock(session_id=uuid.uuid4(),access_digest=b'x'*32);cid=uuid.uuid4()
        cur.fetchone.return_value=({'status':'claim_only'},)
        self.assertEqual(claims.detail(db,admission,cid),{'status':'claim_only'})
        self.assertEqual(cur.execute.call_args.args,('SELECT mobster_operator_claim_detail(%s,%s,%s)',(admission.session_id,admission.access_digest,cid)))
        cur.fetchone.return_value=({'conflict':True},)
        with self.assertRaises(CaseConflict):claims.decide(db,admission,cid,b'body')
        cur.fetchone.return_value=(None,)
        with self.assertRaises(CaseUnavailable):claims.detail(db,admission,cid)

class RightsClaimReviewHttpTests(TestCase):
    setUp=http_tests.OperatorHttpTests.setUp
    call=http_tests.OperatorHttpTests.call
    def test_pagination_preserves_the_exact_signed_cursor(self):
        path='/admin/rights-claims'; cursor=uuid.uuid4(); query='after='+str(cursor)
        raw_target='/v1'+path+'?'+query
        headers={'HTTP_X_MOBSTER_OPERATOR_SIGNATURE':'c3ludGhldGlj','HTTP_X_MOBSTER_OPERATOR_CHALLENGE':'synthetic'}
        admission=Mock(account_id=uuid.uuid4(),session_id=uuid.uuid4())
        self.sessions.authorize_request.return_value=admission
        with patch.object(claims,'configured',return_value=True),patch.object(claims,'page',return_value={'items':[]}) as page:
            self.assertEqual(self.call(path,method='GET',authorization='Operator '+self.token,QUERY_STRING=query,RAW_URI=raw_target,**headers)[0],'200 OK')
            self.assertEqual(self.sessions.authorize_request.call_args.kwargs['raw_target'],raw_target.encode('ascii'))
            page.assert_called_once_with(self.db,admission,cursor)
            self.sessions.authorize_request.reset_mock(); page.reset_mock()
            for invalid in ('after=bad',query+'&after='+str(cursor),'limit=100'):
                self.assertEqual(self.call(path,method='GET',authorization='Operator '+self.token,QUERY_STRING=invalid,RAW_URI='/v1'+path+'?'+invalid,**headers)[0],'400 Bad Request')
            self.assertEqual(self.call(path,method='GET',authorization='Operator '+self.token,QUERY_STRING=query,RAW_URI='/v1'+path,**headers)[0],'400 Bad Request')
            detail=path+'/'+str(uuid.uuid4())
            self.assertEqual(self.call(detail,method='GET',authorization='Operator '+self.token,QUERY_STRING=query,RAW_URI='/v1'+detail+'?'+query,**headers)[0],'400 Bad Request')
            self.sessions.authorize_request.assert_not_called(); page.assert_not_called()

    def test_default_off_and_exact_stepup_for_evidence_and_decision(self):
        headers={'HTTP_X_MOBSTER_OPERATOR_SIGNATURE':'c3ludGhldGlj','HTTP_X_MOBSTER_OPERATOR_CHALLENGE':'synthetic'}
        cid=uuid.uuid4();result={'claimId':str(cid)}
        self.sessions.authorize_request.return_value=Mock(account_id=uuid.uuid4(),session_id=uuid.uuid4())
        path='/admin/rights-claims/'+str(cid)
        body={'expectedClaimRevision':1,'expectedReviewRevision':0,'action':'needs_documentation','reasonCode':'document_digest_only'}
        with patch.object(claims,'configured',return_value=False):
            self.assertEqual(self.call(path,method='GET',authorization='Operator '+self.token,**headers)[0],'404 Not Found')
        with patch.object(claims,'configured',return_value=True),patch.object(claims,'detail',return_value=result),patch.object(claims,'page',return_value={'items':[]}),patch.object(claims,'decide',return_value=result) as decide:
            self.assertEqual(self.call('/admin/rights-claims',method='GET',authorization='Operator '+self.token,**headers)[0],'200 OK')
            self.assertEqual(self.call(path,method='GET',authorization='Operator '+self.token,**headers)[0],'200 OK')
            self.assertEqual(self.cur.execute.call_args.args[1][-1],cid)
            self.assertEqual(self.call(path+'/actions',payload=body,authorization='Operator '+self.token,**headers)[0],'401 Unauthorized')
            self.sessions.consume_step_up.return_value=False
            self.assertEqual(self.call(path+'/actions',payload=body,authorization='Operator '+self.token,HTTP_X_MOBSTER_OPERATOR_STEP_UP=self.token,**headers)[0],'401 Unauthorized')
            decide.assert_not_called()
            self.sessions.consume_step_up.return_value=True
            self.assertEqual(self.call(path+'/actions',payload=body,authorization='Operator '+self.token,HTTP_X_MOBSTER_OPERATOR_STEP_UP=self.token,**headers)[0],'200 OK')
            decide.assert_called_once()
