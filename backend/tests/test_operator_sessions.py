import secrets
import unittest
from unittest.mock import Mock

from mobster.operator_proof import token_digest,request_context
from mobster.operator_sessions import OperatorSessions,_digest,_refresh_context


class OperatorSessionsTests(unittest.TestCase):
    def test_malformed_credentials_and_context_fail_before_db(self):
        login=Mock(); db=Mock(); sessions=OperatorSessions(login)
        self.assertIsNone(sessions.begin(db,token='consumer',kind='request',context_sha256=b'x'*32))
        self.assertIsNone(sessions.begin(db,token=secrets.token_urlsafe(32),kind='login',context_sha256=b'x'*32))
        self.assertIsNone(sessions.begin(db,token=secrets.token_urlsafe(32),kind='request',context_sha256=b'x'))
        self.assertIsNone(sessions.authorize_request(db,token='x',challenge='x',signature_der=b'x',method='GET',raw_target=b'//wrong',body=b''))
        self.assertFalse(sessions.consume_step_up(db,{},'bad'))
        db.cursor.assert_not_called(); login.authority.assert_not_called()

    def test_refresh_binding_is_distinct_and_canonical(self):
        a,b=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
        self.assertEqual(_digest(a),token_digest(a))
        self.assertNotEqual(_refresh_context(_digest(a)),_refresh_context(_digest(b)))
        self.assertNotEqual(_refresh_context(_digest(a)),request_context('POST',b'/admin/auth/refresh',a.encode()))
        self.assertIsNone(_digest(a[:-1]+'B')) # noncanonical base64 final pad bits

    def test_disabled_authority_with_well_formed_request_stays_locked(self):
        login=Mock(); login.authority.return_value=None
        db=Mock(); sessions=OperatorSessions(login)
        self.assertIsNone(sessions.begin(db,token=secrets.token_urlsafe(32),kind='request',context_sha256=b'x'*32))
        self.assertIsNone(sessions.rotate(db,token=secrets.token_urlsafe(32),challenge=secrets.token_urlsafe(32),signature_der=b'x'))
        db.cursor.assert_not_called()
