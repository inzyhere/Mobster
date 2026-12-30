import secrets,uuid,unittest
from unittest.mock import Mock,MagicMock,patch
from backend.tests import test_operator_http as http_tests
from mobster import operator_appeals as appeals
from mobster.operator_cases import CaseConflict


class OperatorAppealsTests(unittest.TestCase):
    def test_canonical_query_and_revision_policy(self):
        self.assertEqual(appeals.query_input('state=submitted&limit=25'),{'state':'submitted','limit':25,'cursor':None})
        for q in ('','limit=25&state=submitted','state=all&limit=25','state=submitted&limit=51','state=submitted&limit=25&recipient=other'):
            with self.assertRaises(ValueError):appeals.query_input(q)
        appeals.evidence_input({'expectedRevision':1,'purpose':'review_appeal_statement'})
        good={'expectedRevision':1,'expectedCaseRevision':2,'action':'overturn','reasonCode':'mistake_confirmed'}
        appeals.decision_input(good)
        for changed in ({'expectedRevision':True},{'instruction':'raw SQL'},{'action':'delete'},{'reasonCode':'policy_upheld'}):
            with self.assertRaises(ValueError):appeals.decision_input(good|changed)

    def test_overturn_releases_exact_prepared_case_with_revision(self):
        db=MagicMock();cur=db.cursor.return_value.__enter__.return_value
        admission=Mock(session_id=uuid.uuid4(),access_digest=b'x'*32)
        appeal,case,decision=uuid.uuid4(),uuid.uuid4(),uuid.uuid4()
        cur.fetchone.side_effect=[({'appealId':str(appeal),'caseId':str(case),'caseRevision':5,'policyCode':'spam','activeHold':True},),
                                  ({'appealId':str(appeal),'state':'overturned','revision':2,'effect':'restored'},)]
        data={'expectedRevision':1,'expectedCaseRevision':5,'action':'overturn','reasonCode':'mistake_confirmed'}
        with patch('mobster.operator_appeals.case_decide',return_value={'decisionId':str(decision)}) as release:
            result=appeals.decide(db,admission,appeal,b'synthetic exact bytes',data)
            self.assertEqual(result['effect'],'restored')
            release.assert_called_once_with(db,admission,case,expected=5,action='release',policy='spam')
            self.assertEqual(cur.execute.call_args.args[1][-1],decision)

    def test_conflict_prevents_release(self):
        db=MagicMock();cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=({'conflict':True},)
        with patch('mobster.operator_appeals.case_decide') as release,self.assertRaises(CaseConflict):
            appeals.decide(db,Mock(),uuid.uuid4(),b'text',{'action':'overturn'})
        release.assert_not_called()


class OperatorAppealHttpTests(unittest.TestCase):
    setUp=http_tests.OperatorHttpTests.setUp
    call=http_tests.OperatorHttpTests.call
    def test_appeal_evidence_requires_receipt_and_audits_id(self):
        self.sessions.authorize_request.return_value=Mock(account_id=uuid.uuid4(),session_id=uuid.uuid4(),access_digest=b'x'*32)
        self.sessions.consume_step_up.return_value=False
        identifier=uuid.uuid4()
        headers={'HTTP_X_MOBSTER_OPERATOR_SIGNATURE':'c3ludGhldGlj','HTTP_X_MOBSTER_OPERATOR_CHALLENGE':'synthetic',
                 'HTTP_X_MOBSTER_OPERATOR_STEP_UP':secrets.token_urlsafe(32)}
        path='/admin/appeals/'+str(identifier)+'/evidence'
        data={'expectedRevision':1,'purpose':'review_appeal_statement'}
        with patch('mobster.operator_appeals.evidence',return_value={'appealId':str(identifier),'statement':'synthetic'}) as evidence:
            self.assertEqual(self.call(path,payload=data,authorization='Operator '+self.token,**headers)[0],'401 Unauthorized')
            evidence.assert_not_called()
            self.sessions.consume_step_up.return_value=True
            self.assertEqual(self.call(path,payload=data,authorization='Operator '+self.token,**headers)[0],'200 OK')
            self.assertEqual(self.cur.execute.call_args.args[1][-1],identifier)
            self.assertNotIn('synthetic',str(self.cur.execute.call_args.args[1]))
