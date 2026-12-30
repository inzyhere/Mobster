import hashlib,io,json,secrets,uuid,unittest
from unittest.mock import MagicMock,Mock,patch
from mobster import moderation_push as push
from mobster.push_outbox import Job
from mobster.push_transport import FcmTransport,SendResult
from mobster.consumer_moderation import ConsumerModerationHttp

class ModerationPushTests(unittest.TestCase):
    def setUp(self):
        self.db=MagicMock();self.db.__enter__.return_value=self.db
        self.cursor=self.db.cursor.return_value.__enter__.return_value
        self.notice,self.binding,self.owner,self.lease=map(str,(uuid.uuid4(),uuid.uuid4(),uuid.uuid4(),uuid.uuid4()))
        self.job=Job(self.notice,self.binding,self.owner,self.lease,1)

    def test_distinct_opaque_envelope(self):
        session=MagicMock();session.post.return_value.status_code=200
        self.assertEqual(FcmTransport('mobster-test',session).send_moderation('test-token',self.notice,self.binding),SendResult('accepted'))
        self.assertEqual(session.post.call_args.kwargs['json']['message']['data'],
            {'schema':'mobster.native.moderation.v1','notificationId':self.notice,'bindingId':self.binding})
        self.assertNotIn('notification',session.post.call_args.kwargs['json']['message'])

    def test_worker_claim_and_authorization(self):
        self.cursor.fetchone.return_value=(self.notice,self.binding,self.owner,3)
        self.assertEqual(push.claim(self.db).attempts,3)
        self.assertIn('FOR UPDATE SKIP LOCKED',self.cursor.execute.call_args.args[0])
        self.cursor.fetchone.return_value=None
        self.assertIsNone(push.authorized_token(self.db,self.job))
        query,args=self.cursor.execute.call_args.args
        for predicate in ('s.account_id=j.recipient_id','j.recipient_id=%s','j.outcome IS NULL',
                          's.revoked_at IS NULL','mobster_consumer_session_assured','r.expires_at>now()'):
            self.assertIn(predicate,query)
        self.assertEqual(args,(self.notice,self.binding,self.lease,self.owner))
        self.assertNotIn('mobster_moderation_notice n',query)

    def test_stale_lease_and_retry(self):
        self.cursor.fetchone.return_value=None
        self.assertFalse(push.finish(self.db,self.job,'unregistered'))
        self.assertEqual(self.cursor.execute.call_count,1)
        self.cursor.fetchone.return_value=(self.binding,)
        self.assertTrue(push.finish(self.db,self.job,'retry',10**30))
        self.assertEqual(self.cursor.execute.call_args.args[1][2:4],(900,900))

    def test_suppressed_never_calls_transport(self):
        transport=Mock()
        with patch.object(push,'claim',return_value=self.job),patch.object(push,'authorized_token',return_value=None),patch.object(push,'finish',return_value=True):
            self.assertEqual(push.process_one(Mock(return_value=self.db),transport),'suppressed')
        transport.send_moderation.assert_not_called()

    def call(self,header,query):
        start=Mock()
        http=ConsumerModerationHttp(Mock(),Mock(return_value=self.db),True)
        body=http({'PATH_INFO':'/me/moderation/notices/'+self.notice+'/push','REQUEST_METHOD':'GET','QUERY_STRING':query,
                   'HTTP_AUTHORIZATION':header,'wsgi.input':io.BytesIO()},start)
        return start.call_args.args[0],json.loads(b''.join(body))

    def test_native_exact_binding_status_only(self):
        bearer=secrets.token_urlsafe(32)
        self.cursor.fetchone.return_value=(1,)
        with patch('mobster.consumer_moderation.PasswordAuthService.authenticate_access_token',return_value=self.owner):
            self.assertEqual(self.call('Bearer '+bearer,'bindingId='+self.binding),('200 OK',{'unread':True}))
            query,args=self.cursor.execute.call_args.args
            self.assertEqual(args,(uuid.UUID(self.notice),self.owner,uuid.UUID(self.binding),hashlib.sha256(bearer.encode()).digest()))
            self.assertIn('n.read_at IS NULL',query)
            self.assertIn('d.session_id',query)
            self.assertEqual(self.call('Bearer '+bearer,'bindingId='+self.binding+'&other=x')[0],'400 Bad Request')
            self.cursor.fetchone.return_value=None
            self.assertEqual(self.call('Bearer '+bearer,'bindingId='+self.binding)[0],'404 Not Found')
        self.assertEqual(self.call('Operator '+bearer,'bindingId='+self.binding)[0],'401 Unauthorized')
