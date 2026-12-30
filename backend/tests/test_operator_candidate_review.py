import uuid
from unittest import TestCase
from unittest.mock import Mock,patch,MagicMock
from mobster import operator_candidate_review as candidate
from mobster.operator_cases import CaseConflict,CaseUnavailable
import test_operator_http as http_tests

class CandidateReviewTests(TestCase):
    def test_actions_only_triage(self):
        data={'expectedRevision':0,'expectedReferenceRevision':2,'action':'needs_rights_evidence','reasonCode':'ownership_conflict'}
        candidate.action_input(data)
        for invalid in (dict(data,action='remove'),dict(data,expectedReferenceRevision=0),dict(data,reasonCode='authorized_use'),dict(data,referenceId=str(uuid.uuid4()))):
            with self.assertRaises(ValueError):candidate.action_input(invalid)
        candidate.action_input(dict(data,action='reviewed_no_action',reasonCode='authorized_use'))

    def test_exact_definer_arguments(self):
        db=MagicMock();cur=db.cursor.return_value.__enter__.return_value
        admission=Mock(session_id=uuid.uuid4(),access_digest=b'x'*32)
        ref,target=uuid.uuid4(),uuid.uuid4()
        cur.fetchone.return_value=({'status':'candidate_only'},)
        self.assertEqual(candidate.detail(db,admission,ref,target),{'status':'candidate_only'})
        self.assertEqual(cur.execute.call_args.args,('SELECT mobster_operator_candidate_detail(%s,%s,%s,%s)',(admission.session_id,admission.access_digest,ref,target)))
        cur.fetchone.return_value=({'conflict':True},)
        with self.assertRaises(CaseConflict):candidate.review(db,admission,ref,target,b'exact signed body')
        cur.fetchone.return_value=(None,)
        with self.assertRaises(CaseUnavailable):candidate.detail(db,admission,ref,target)

class CandidateReviewHttpTests(TestCase):
    setUp=http_tests.OperatorHttpTests.setUp
    call=http_tests.OperatorHttpTests.call
    def test_default_off_and_step_up(self):
        headers={'HTTP_X_MOBSTER_OPERATOR_SIGNATURE':'c3ludGhldGlj','HTTP_X_MOBSTER_OPERATOR_CHALLENGE':'synthetic'}
        ref,target=uuid.uuid4(),uuid.uuid4();result={'referenceId':str(ref),'contentId':str(target)}
        self.sessions.authorize_request.return_value=Mock(account_id=uuid.uuid4(),session_id=uuid.uuid4())
        path='/admin/references/'+str(ref)+'/matches/'+str(target)
        body={'expectedRevision':0,'expectedReferenceRevision':2,'action':'needs_rights_evidence','reasonCode':'ownership_conflict'}
        with patch.object(candidate,'configured',return_value=False):
            self.assertEqual(self.call(path,method='GET',authorization='Operator '+self.token,**headers)[0],'404 Not Found')
        with patch.object(candidate,'configured',return_value=True),patch.object(candidate,'detail',return_value=result),patch.object(candidate,'review',return_value=result) as review:
            self.assertEqual(self.call(path,method='GET',authorization='Operator '+self.token,**headers)[0],'200 OK')
            self.assertEqual(self.cur.execute.call_args.args[1][-2:],(ref,target))
            self.assertEqual(self.call(path+'/review',payload=body,authorization='Operator '+self.token,**headers)[0],'401 Unauthorized')
            self.sessions.consume_step_up.return_value=False
            self.assertEqual(self.call(path+'/review',payload=body,authorization='Operator '+self.token,HTTP_X_MOBSTER_OPERATOR_STEP_UP=self.token,**headers)[0],'401 Unauthorized')
            review.assert_not_called()
            self.sessions.consume_step_up.return_value=True
            self.assertEqual(self.call(path+'/review',payload=body,authorization='Operator '+self.token,HTTP_X_MOBSTER_OPERATOR_STEP_UP=self.token,**headers)[0],'200 OK')
            review.assert_called_once()
