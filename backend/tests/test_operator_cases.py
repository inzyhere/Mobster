import base64
import secrets
import unittest
import uuid
from unittest.mock import Mock,MagicMock,patch
from backend.tests import test_operator_http as http_tests
from mobster import operator_cases as cases


class OperatorCasesTests(unittest.TestCase):
    def test_inputs_require_exact_revision_and_allowlisted_actions(self):
        self.assertEqual(cases.triage_input({'expectedRevision':0,'priority':'high','triageState':'in_review'}),
                         {'expected':0,'priority':'high','triage_state':'in_review'})
        self.assertEqual(cases.decision_input({'expectedRevision':3,'action':'hold','policyCode':'rights'}),
                         {'expected':3,'action':'hold','policy':'rights'})
        for data in ({'expectedRevision':True,'action':'hold','policyCode':'rights'},
                     {'expectedRevision':1,'action':'delete','policyCode':'rights'},
                     {'expectedRevision':1,'action':'hold','policyCode':'arbitrary'},
                     {'expectedRevision':1,'action':'hold','policyCode':'rights','query':'SQL'}):
            with self.assertRaises(ValueError):cases.decision_input(data)
        with self.assertRaises(ValueError):cases.evidence_input({'expectedRevision':0,'purpose':'all_private_data'})

    def test_decision_refuses_if_append_only_table_not_ready(self):
        db=MagicMock();cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=(False,)
        with self.assertRaises(RuntimeError):
            cases.decide(db,Mock(),uuid.uuid4(),expected=0,action='hold',policy='rights')
        self.assertEqual(cur.execute.call_count,1)

    def test_stale_case_revision_rejects_before_evidence_or_mutation(self):
        db=MagicMock();cur=db.cursor.return_value.__enter__.return_value
        case_id,content,subject=uuid.uuid4(),uuid.uuid4(),uuid.uuid4()
        cur.fetchone.return_value=(case_id,content,None,subject,'pending','social_post','text','published','approved','clean','cleared','available',None,None,2,'normal','open')
        with self.assertRaises(cases.CaseConflict):
            cases.triage(db,Mock(account_id=uuid.uuid4()),case_id,expected=1,priority='high',triage_state='in_review')
        self.assertEqual(cur.execute.call_count,1)


class OperatorCaseHttpTests(unittest.TestCase):
    setUp=http_tests.OperatorHttpTests.setUp
    call=http_tests.OperatorHttpTests.call

    def set_admission(self):
        self.admission=Mock(account_id=uuid.uuid4(),session_id=uuid.uuid4())
        self.sessions.authorize_request.return_value=self.admission
        self.sessions.consume_step_up.return_value=True
        self.headers={'HTTP_X_MOBSTER_OPERATOR_SIGNATURE':'c3ludGhldGlj',
                      'HTTP_X_MOBSTER_OPERATOR_CHALLENGE':'synthetic',
                      'HTTP_X_MOBSTER_OPERATOR_STEP_UP':secrets.token_urlsafe(32)}
        self.case=uuid.uuid4()

    def test_evidence_and_decisions_require_exact_step_up(self):
        self.set_admission()
        path='/admin/cases/'+str(self.case)+'/decisions'
        payload={'expectedRevision':0,'action':'hold','policyCode':'rights'}
        with patch('mobster.operator_cases.decide',return_value={'caseId':str(self.case),'revision':1,'effect':'held'}) as decide:
            self.sessions.consume_step_up.return_value=False
            self.assertEqual(self.call(path,payload=payload,authorization='Operator '+self.token,**self.headers)[0],'401 Unauthorized')
            decide.assert_not_called()
            self.sessions.consume_step_up.return_value=True
            self.assertEqual(self.call(path,payload=payload,authorization='Operator '+self.token,**self.headers)[0],'200 OK')
            decide.assert_called_once_with(self.db,self.admission,self.case,expected=0,action='hold',policy='rights')
            self.assertEqual(self.cur.execute.call_args.args[1][-3],self.case)
        with patch('mobster.operator_cases.evidence') as evidence:
            headers={k:v for k,v in self.headers.items() if k!='HTTP_X_MOBSTER_OPERATOR_STEP_UP'}
            self.assertEqual(self.call('/admin/cases/'+str(self.case)+'/evidence',payload={'expectedRevision':1,'purpose':'review_reported_text'},
                                      authorization='Operator '+self.token,**headers)[0],'401 Unauthorized')
            evidence.assert_not_called()

    def test_stale_revision_conflict_commits_denied_audit(self):
        self.set_admission()
        with patch('mobster.operator_cases.decide',side_effect=cases.CaseConflict('stale case revision')):
            status,data=self.call('/admin/cases/'+str(self.case)+'/decisions',
                              payload={'expectedRevision':2,'action':'release','policyCode':'rights'},
                              authorization='Operator '+self.token,**self.headers)
            self.assertEqual(status,'409 Conflict')
            self.assertEqual(data['detail'],'stale case revision')
            self.assertIn('denied',self.cur.execute.call_args.args[1])
            self.assertIsNone(self.cur.execute.call_args.args[1][-1])
            self.sessions.consume_step_up.assert_called_once()
