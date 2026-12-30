import hashlib,json,secrets,unittest,uuid
from unittest.mock import MagicMock,Mock,patch
from mobster.consumer_status_push import ConsumerStatusPushHttp
from mobster import moderation_push
from mobster.push_transport import FcmTransport,SendResult
from mobster.push_outbox import Job

class StatusPushTests(unittest.TestCase):
    def setUp(self):
        self.db=MagicMock();self.db.__enter__.return_value=self.db
        self.cur=self.db.cursor.return_value.__enter__.return_value
        self.event,self.binding,self.owner,self.lease=map(str,(uuid.uuid4(),uuid.uuid4(),uuid.uuid4(),uuid.uuid4()))
        self.job=Job(self.event,self.binding,self.owner,self.lease,1)
    def test_fixed_generic_queue_and_opaque_transport(self):
        self.cur.fetchone.return_value=(self.event,self.binding,self.owner,2)
        self.assertEqual(moderation_push.claim(self.db,status_lane=True).attempts,2)
        self.assertIn('mobster_status_push_job',self.cur.execute.call_args.args[0])
        session=MagicMock();session.post.return_value.status_code=200
        self.assertEqual(FcmTransport('mobster-test',session).send_status('synthetic',self.event,self.binding),SendResult('accepted'))
        self.assertEqual(session.post.call_args.kwargs['json']['message']['data'],
          {'schema':'mobster.native.status.v1','notificationId':self.event,'bindingId':self.binding})
        transport=Mock()
        with patch.object(moderation_push,'claim',return_value=self.job),patch.object(moderation_push,'authorized_token',return_value=None),patch.object(moderation_push,'finish',return_value=True):
            self.assertEqual(moderation_push.process_one(Mock(return_value=self.db),transport,status_lane=True),'suppressed')
        transport.send_status.assert_not_called()
    def test_destination_requires_current_bearer_and_exact_binding(self):
        bearer=secrets.token_urlsafe(32)
        self.cur.fetchone.return_value=({'destination':'rights_claims'},)
        def call(query,ready=True,header='Bearer '+bearer):
            start=Mock();http=ConsumerStatusPushHttp(Mock(),Mock(return_value=self.db),ready)
            body=http({'PATH_INFO':'/me/status-updates/'+self.event+'/push','REQUEST_METHOD':'GET','QUERY_STRING':query,'HTTP_AUTHORIZATION':header},start)
            return start.call_args.args[0],json.loads(b''.join(body))
        self.assertEqual(call('bindingId='+self.binding),('200 OK',{'destination':'rights_claims'}))
        self.assertEqual(self.cur.execute.call_args.args[1],(hashlib.sha256(bearer.encode()).digest(),uuid.UUID(self.event),uuid.UUID(self.binding)))
        self.assertEqual(call('bindingId='+self.binding,False)[0],'404 Not Found')
        self.assertEqual(call('bindingId='+self.binding,header='Operator '+bearer)[0],'401 Unauthorized')
        self.assertEqual(call('bindingId='+self.binding+'&destination=rights_claims')[0],'400 Bad Request')
        self.cur.fetchone.return_value=None
        self.assertEqual(call('bindingId='+self.binding)[0],'404 Not Found')
