import uuid
from unittest import TestCase
from unittest.mock import Mock,patch,MagicMock
from mobster import operator_account_security as accounts
from mobster.operator_cases import CaseConflict,CaseUnavailable
import test_operator_http as http_tests

class AccountSecurityTests(TestCase):
    def test_exact_lookup_and_action_allowlist(self):
        self.assertEqual(accounts.query_input('username=some_user'),'some_user')
        for invalid in ('username=x','username=Some_user','username=a%20b','username=abc&email=secret','limit=10'):
            with self.assertRaises(ValueError):accounts.query_input(invalid)
        accounts.action_input({'expectedRevision':0,'reasonCode':'reported_compromise','action':'revoke_consumer_sessions'})
        for action in ('delete','reset_2fa','set_private','impersonate'):
            with self.assertRaises(ValueError):
                accounts.action_input({'expectedRevision':0,'reasonCode':'reported_compromise','action':action})

    def test_definer_calls_only_and_conflict(self):
        db=MagicMock();cur=db.cursor.return_value.__enter__.return_value
        admission=Mock(session_id=uuid.uuid4(),access_digest=b'x'*32);target=uuid.uuid4()
        cur.fetchone.return_value=({'accountId':str(target)},)
        self.assertEqual(accounts.detail(db,admission,target)['accountId'],str(target))
        self.assertEqual(cur.execute.call_args.args,('SELECT mobster_operator_account_detail(%s,%s,%s)',(admission.session_id,admission.access_digest,target)))
        cur.fetchone.return_value=({'conflict':True},)
        with self.assertRaises(CaseConflict):accounts.revoke(db,admission,target,b'synthetic exact body')
        cur.fetchone.return_value=(None,)
        with self.assertRaises(CaseUnavailable):accounts.lookup(db,admission,'user')

class AccountHttpTests(TestCase):
    setUp=http_tests.OperatorHttpTests.setUp
    call=http_tests.OperatorHttpTests.call
    def test_default_off_exact_read_and_fresh_action_receipt(self):
        headers={'HTTP_X_MOBSTER_OPERATOR_SIGNATURE':'c3ludGhldGlj','HTTP_X_MOBSTER_OPERATOR_CHALLENGE':'synthetic'}
        target=uuid.uuid4();result={'accountId':str(target)}
        self.sessions.authorize_request.return_value=Mock(account_id=uuid.uuid4(),session_id=uuid.uuid4())
        path='/admin/accounts/'+str(target)
        body={'expectedRevision':0,'reasonCode':'credential_risk','action':'revoke_consumer_sessions'}
        with patch.object(accounts,'configured',return_value=False):
            self.assertEqual(self.call(path,method='GET',authorization='Operator '+self.token,**headers)[0],'404 Not Found')
        with patch.object(accounts,'configured',return_value=True),patch.object(accounts,'detail',return_value=result),patch.object(accounts,'revoke',return_value=result) as revoke:
            self.assertEqual(self.call(path,method='GET',authorization='Operator '+self.token,**headers)[0],'200 OK')
            self.assertEqual(self.cur.execute.call_args.args[1][-1],target)
            self.assertEqual(self.call(path+'/session-revocation',payload=body,authorization='Operator '+self.token,**headers)[0],'401 Unauthorized')
            self.sessions.consume_step_up.return_value=False
            self.assertEqual(self.call(path+'/session-revocation',payload=body,authorization='Operator '+self.token,
                HTTP_X_MOBSTER_OPERATOR_STEP_UP=self.token,**headers)[0],'401 Unauthorized')
            revoke.assert_not_called()
            self.sessions.consume_step_up.return_value=True
            self.assertEqual(self.call(path+'/session-revocation',payload=body,authorization='Operator '+self.token,
                HTTP_X_MOBSTER_OPERATOR_STEP_UP=self.token,**headers)[0],'200 OK')
            revoke.assert_called_once()
