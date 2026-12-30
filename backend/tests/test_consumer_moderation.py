import io,json,secrets,unittest,uuid
from unittest.mock import Mock,MagicMock,patch
from mobster.consumer_moderation import ConsumerModerationHttp,query,submit_appeal

class ConsumerModerationTests(unittest.TestCase):
    def setUp(self):
        self.app=Mock(return_value=[b'public'])
        self.db=MagicMock();self.db.__enter__.return_value=self.db
        self.factory=Mock(return_value=self.db);self.http=ConsumerModerationHttp(self.app,self.factory,True)
        self.owner=str(uuid.uuid4())
    def call(self,path,method='GET',payload=None,header=None,ready=True):
        raw=json.dumps(payload or {}).encode() if method=='POST' else b''
        env={'PATH_INFO':path,'REQUEST_METHOD':method,'CONTENT_LENGTH':str(len(raw)),'CONTENT_TYPE':'application/json',
             'wsgi.input':io.BytesIO(raw),'QUERY_STRING':'','HTTP_AUTHORIZATION':header or ''}
        start=Mock();http=self.http if ready else ConsumerModerationHttp(self.app,self.factory)
        data=json.loads(b''.join(http(env,start)))
        return start.call_args.args[0],data
    def test_native_session_and_explicit_recipient(self):
        with patch('mobster.consumer_moderation.PasswordAuthService.authenticate_access_token',return_value=self.owner) as auth,patch('mobster.consumer_moderation.list_notices',return_value={'items':[]}) as notices:
            self.assertEqual(self.call('/me/moderation/notices',header='Operator '+secrets.token_urlsafe(32))[0],'401 Unauthorized')
            self.assertEqual(self.call('/me/moderation/notices',header='Bearer '+secrets.token_urlsafe(32),ready=False)[0],'404 Not Found')
            self.assertEqual(self.call('/me/moderation/notices',header='Bearer '+secrets.token_urlsafe(32))[0],'200 OK')
            auth.assert_called_once();notices.assert_called_once_with(self.db,self.owner,25,None)
            self.app.assert_not_called()
    def test_appeal_uses_verified_recipient_not_payload(self):
        notice=uuid.uuid4()
        with patch('mobster.consumer_moderation.PasswordAuthService.authenticate_access_token',return_value=self.owner),patch('mobster.consumer_moderation.submit_appeal',return_value={'state':'submitted'}) as submit:
            data={'reason':'mistake','statement':'synthetic'}
            self.assertEqual(self.call('/me/moderation/notices/'+str(notice)+'/appeal','POST',data,'Bearer '+secrets.token_urlsafe(32))[0],'200 OK')
            submit.assert_called_once_with(self.db,self.owner,notice,data)
        cur=self.db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=None
        self.assertIsNone(submit_appeal(self.db,self.owner,notice,{'reason':'mistake','statement':'synthetic'}))
        self.assertIn('recipient_id=%s',cur.execute.call_args.args[0])
    def test_invalid_query(self):
        for raw in ('limit=51','cursor=bad','limit=2&limit=3','recipient=other'):
            with self.assertRaises(ValueError):query(raw)
