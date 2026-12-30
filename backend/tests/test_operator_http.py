import base64
import io
import json
import secrets
import unittest
import uuid
from unittest.mock import Mock,MagicMock
from mobster.operator_http import OperatorHttp,configured_operator


class OperatorHttpTests(unittest.TestCase):
    def setUp(self):
        self.consumer=Mock(return_value=[b'public'])
        self.db=MagicMock(); self.factory=Mock(return_value=self.db)
        self.db.__enter__.return_value=self.db
        self.cur=MagicMock(); self.db.cursor.return_value.__enter__.return_value=self.cur
        self.cur.fetchone.return_value=(True,)
        self.sessions=Mock()
        self.http=OperatorHttp(self.consumer,self.factory,self.sessions)
        self.token=secrets.token_urlsafe(32)

    def call(self,path,method='POST',payload=None,authorization=None,app=None,**extra):
        raw=json.dumps(payload or {}).encode() if method=='POST' else b''
        env=dict(PATH_INFO=path,RAW_URI='/v1'+path,REQUEST_METHOD=method,QUERY_STRING='',CONTENT_LENGTH=str(len(raw)),CONTENT_TYPE='application/json',**{'wsgi.input':io.BytesIO(raw)})
        if authorization: env['HTTP_AUTHORIZATION']=authorization
        env.update(extra)
        start=Mock(); response=b''.join((app or self.http)(env,start))
        return start.call_args.args[0],json.loads(response)

    def test_default_off_never_falls_through_to_consumer(self):
        status,_=self.call('/admin/auth/options',payload={'deviceId':str(uuid.uuid4())},app=OperatorHttp(self.consumer,self.factory,None))
        self.assertEqual(status,'404 Not Found')
        self.assertEqual(self.call('/admin/accounts')[0],'404 Not Found')
        self.consumer.assert_not_called(); self.factory.assert_not_called()

    def test_consumer_bearer_and_rewrite_header_are_rejected(self):
        self.assertEqual(self.call('/admin/auth/challenge',payload={'kind':'request','contextSha256':None},authorization='Bearer '+self.token)[0],'401 Unauthorized')
        self.assertEqual(self.call('/admin/auth/options',payload={'deviceId':str(uuid.uuid4())},RAW_URI='/v1/admin/auth/%6fptions')[0],'400 Bad Request')
        self.assertEqual(self.call('/admin/auth/options',payload={'deviceId':str(uuid.uuid4())},RAW_URI='')[0],'400 Bad Request')
        self.factory.assert_not_called()

    def test_operator_login_cannot_issue_without_append_only_audit(self):
        device=uuid.uuid4(); self.sessions.login.begin.return_value={'challenge':'synthetic'}
        status,result=self.call('/admin/auth/options',payload={'deviceId':str(device)})
        self.assertEqual(status,'200 OK'); self.sessions.login.begin.assert_called_once_with(self.db,device_id=device)
        self.assertIn('INSERT INTO mobster_operator_audit',self.cur.execute.call_args.args[0])
        self.assertNotIn('synthetic',str(self.cur.execute.call_args.args))
        self.cur.fetchone.return_value=(False,)
        status,_=self.call('/admin/auth/options',payload={'deviceId':str(device)})
        self.assertEqual(status,'503 Service Unavailable'); self.assertEqual(self.sessions.login.begin.call_count,1)

    def test_invalid_signature_or_duplicate_json_never_hits_database(self):
        status,_=self.call('/admin/auth/refresh',authorization='Operator '+self.token,HTTP_X_MOBSTER_OPERATOR_SIGNATURE='bad=')
        self.assertEqual(status,'400 Bad Request')
        raw=b'{"deviceId":"a","deviceId":"b"}'
        self.assertEqual(self.call('/admin/auth/options',**{'wsgi.input':io.BytesIO(raw),'CONTENT_LENGTH':str(len(raw))})[0],'400 Bad Request')
        self.factory.assert_not_called()

    def test_no_token_leaks_on_audit_failure(self):
        self.sessions.login.complete.return_value={'accessToken':'secret','refreshToken':'sensitive'}
        self.cur.execute.side_effect=[None,RuntimeError('synthetic internal secret')]
        result=self.call('/admin/auth/verify',payload={'challenge':self.token,'credential':{},'signature':base64.urlsafe_b64encode(b'synthetic').decode().rstrip('='),'code':'123456'})
        self.assertEqual(result,('503 Service Unavailable',{'error':'operator_unavailable'}))
        self.assertNotIn('secret',str(result))

    def test_configuration_requires_independent_key_and_explicit_readiness(self):
        passkey=Mock(rp_id='mobster.online',expected_origins=('https://mobster.online',))
        key=base64.b64encode(secrets.token_bytes(32)).decode()
        other=base64.b64encode(secrets.token_bytes(32)).decode()
        env={'MOBSTER_OPERATOR_AUTH_READY':'true','MOBSTER_OPERATOR_RP_ID':'admin.mobster.online',
             'MOBSTER_OPERATOR_ANDROID_ORIGIN':'android:apk-key-hash:'+self.token,
             'MOBSTER_OPERATOR_FACTOR_KEYRING_JSON':json.dumps({'o':key}), 'MOBSTER_OPERATOR_FACTOR_ACTIVE_KEY_ID':'o',
             'MOBSTER_FACTOR_KEYRING_JSON':json.dumps({'c':key}), 'MOBSTER_FACTOR_ACTIVE_KEY_ID':'c'}
        self.assertIsNone(configured_operator(env,passkey))
        env['MOBSTER_FACTOR_KEYRING_JSON']=json.dumps({'c':other})
        self.assertIsNotNone(configured_operator(env,passkey))
        self.assertIsNone(configured_operator(env|{'MOBSTER_OPERATOR_AUTH_READY':'false'},passkey))
