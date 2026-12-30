"""Synthetic adapter-boundary tests; no storage or real media reads."""
from datetime import datetime,timezone
import io
import json
import uuid
from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock,patch,MagicMock

from mobster import operator_media as media
from mobster.neon_object_storage import NeonObjectStorage
from mobster.operator_cases import CaseConflict,CaseUnavailable
from mobster.operator_http import OperatorHttp
from mobster.ephemeral_api import Problem
import test_operator_http as http_tests


def fixture():
    asset=uuid.uuid4();digest='a'*64
    verified=media.Snapshot(asset,'image','image/png',10,digest,
        'private/fluxhub/immutable/'+str(asset)+'/'+digest,
        'sha256:'+digest+':'+'b'*32+':2026-12-30T00:00:00+00:00',uuid.uuid4(),uuid.uuid4())
    return media.ReadTicket(uuid.uuid4(),uuid.uuid4(),0,verified,2,5)


def synthetic_storage(ticket):
    adapter=object.__new__(NeonObjectStorage);adapter.review_only=True;adapter.bucket='fixture'
    adapter.client=Mock();adapter.get_object_version=Mock(return_value=ticket.snapshot.version)
    body=io.BytesIO(b'abcd')
    adapter.client.get_object.return_value={'Body':body,'ContentLength':4,'ContentRange':'bytes 2-5/10',
        'ETag':'"'+'b'*32+'"','LastModified':datetime(2026,12,30,tzinfo=timezone.utc),
        'ResponseMetadata':{'HTTPStatusCode':206}}
    return adapter,body


class ProviderRangeTests(TestCase):
    def test_exact_immutable_range_and_closed_body(self):
        ticket=fixture();storage,body=synthetic_storage(ticket)
        with patch.object(media,'configured',return_value=True):
            self.assertEqual(media.fetch_chunk(storage,ticket),b'abcd')
        storage.client.get_object.assert_called_once_with(Bucket='fixture',Key=ticket.snapshot.storage_key,
            IfMatch='"'+'b'*32+'"',Range='bytes=2-5')
        self.assertTrue(body.closed)

    def test_version_change_no_get_and_range_mismatch_no_bytes(self):
        ticket=fixture();storage,body=synthetic_storage(ticket);storage.get_object_version.return_value='changed'
        with patch.object(media,'configured',return_value=True):
            with self.assertRaises(CaseConflict):media.fetch_chunk(storage,ticket)
        storage.client.get_object.assert_not_called()
        body.close()
        for key,value in (('ContentRange','bytes 1-4/10'),('ContentLength',5),('ETag','other'),('LastModified','other')):
            storage,body=synthetic_storage(ticket);storage.client.get_object.return_value[key]=value
            with patch.object(media,'configured',return_value=True):
                with self.assertRaises(CaseConflict):media.fetch_chunk(storage,ticket)
            self.assertTrue(body.closed)

    def test_short_or_extra_bytes_are_never_returned(self):
        for raw in (b'ab',b'abcde'):
            ticket=fixture();storage,body=synthetic_storage(ticket);body.close()
            stream=io.BytesIO(raw);storage.client.get_object.return_value['Body']=stream
            with patch.object(media,'configured',return_value=True):
                with self.assertRaises(CaseUnavailable):media.fetch_chunk(storage,ticket)
            self.assertTrue(stream.closed)

    def test_only_dedicated_https_no_retry_adapter_accepted(self):
        with patch('mobster.neon_object_storage.boto3.client') as client:
            storage=NeonObjectStorage(endpoint='https://fixture.invalid',region='fixture',access_key_id='synthetic',
                 secret_access_key='synthetic',bucket='fixture',review_only=True)
            self.assertTrue(media.eligible_storage(storage))
            config=client.call_args.kwargs['config']
            self.assertEqual(config.retries['total_max_attempts'],1)
            self.assertEqual(config.read_timeout,8)
            with self.assertRaises(ValueError):
                NeonObjectStorage(endpoint='http://fixture.invalid',region='fixture',access_key_id='synthetic',
                    secret_access_key='synthetic',bucket='fixture',review_only=True)
        generic=Mock();self.assertFalse(media.eligible_storage(generic))


class MediaGatewayHttpTests(TestCase):
    def setUp(self):
        http_tests.OperatorHttpTests.setUp(self)
        self.ticket=fixture()
        self.storage,_=synthetic_storage(self.ticket)
        self.storage.client.get_object.return_value['Body'].close()
        self.http=OperatorHttp(self.consumer,self.factory,self.sessions,media_storage=self.storage)
        self.admission=Mock(account_id=uuid.uuid4(),session_id=uuid.uuid4())
        self.sessions.authorize_request.return_value=self.admission
        self.sessions.consume_step_up.return_value=True
        self.headers={'HTTP_X_MOBSTER_OPERATOR_SIGNATURE':'c3ludGhldGlj','HTTP_X_MOBSTER_OPERATOR_CHALLENGE':'synthetic'}
        self.path='/admin/cases/'+str(self.ticket.case_id)+'/media'
        self.query=f'grant={self.ticket.grant_id}&first=2&last=5'

    def raw(self,*,method='GET',path=None,query=None,payload=None,**extra):
        path=path or self.path
        query=self.query if query is None else query
        raw=json.dumps(payload).encode() if payload is not None else b''
        env=dict(PATH_INFO=path,RAW_URI='/v1'+path+('?' + query if query else ''),REQUEST_METHOD=method,
                 QUERY_STRING=query,CONTENT_LENGTH=str(len(raw)),CONTENT_TYPE='application/json',
                 HTTP_AUTHORIZATION='Operator '+self.token,**{'wsgi.input':io.BytesIO(raw)},**self.headers)
        env.update(extra)
        start=Mock();response=self.http(env,start)
        try:data=b''.join(response)
        finally:
            if hasattr(response,'close'):response.close()
        status,headers=start.call_args.args
        return status,dict(headers),data

    def test_reservation_commits_before_io_and_audit_before_response(self):
        order=[]
        self.db.__exit__.side_effect=lambda *args:order.append('db-commit')
        self.db.__enter__.side_effect=lambda : self.db
        with patch.object(media,'configured',return_value=True),patch.object(media,'reserve',return_value=self.ticket) as reserve,patch.object(media,'fetch_chunk',side_effect=lambda *_:order.append('fetch') or b'abcd'),patch.object(media,'revalidate',side_effect=lambda *_:order.append('recheck') or True),patch.object(media,'mark_ready',side_effect=lambda *_:order.append('ready')) as ready:
            status,headers,data=self.raw()
            self.assertEqual((status,data),('206 Partial Content',b'abcd'))
            self.assertEqual(order,['db-commit','fetch','recheck','ready','db-commit'])
            ready.assert_called_once_with(self.db,self.admission,self.ticket)
            self.assertEqual(headers['X-Mobster-Review-Range-Id'],str(self.ticket.request_id))
            self.assertEqual(headers['Content-Range'],'bytes 2-5/10')
            self.assertIn('no-store',headers['Cache-Control'])
            self.assertEqual(self.sessions.authorize_request.call_args.kwargs['raw_target'],('/v1'+self.path+'?'+self.query).encode())
            reserve.assert_called_once_with(self.db,self.admission,self.ticket.case_id,self.ticket.grant_id,2,5)
            events=[call.args[1] for call in self.cur.execute.call_args_list if 'INSERT INTO mobster_operator_audit' in call.args[0]]
            self.assertEqual([event[1] for event in events],['case_media_range_reserved','case_media_range_ready'])
            self.assertTrue(all(event[2]=='success' and event[-3]==self.ticket.request_id for event in events))
            self.assertNotIn(self.ticket.snapshot.storage_key,str(events))

    def test_denial_and_failed_commit_never_fetch(self):
        with patch.object(media,'configured',return_value=True),patch.object(media,'reserve',side_effect=Problem(429,'budget_exhausted')),patch.object(media,'fetch_chunk') as fetch:
            self.assertEqual(self.raw()[0],'429 Too Many Requests');fetch.assert_not_called()
        self.db.__exit__.side_effect=RuntimeError('commit failed')
        with patch.object(media,'configured',return_value=True),patch.object(media,'reserve',return_value=self.ticket),patch.object(media,'fetch_chunk') as fetch:
            self.assertEqual(self.raw()[0],'503 Service Unavailable');fetch.assert_not_called()

    def test_revalidation_denial_does_not_return_bytes(self):
        with patch.object(media,'configured',return_value=True),patch.object(media,'reserve',return_value=self.ticket),patch.object(media,'fetch_chunk',return_value=b'abcd'),patch.object(media,'revalidate',return_value=False):
            status,_,data=self.raw()
            self.assertEqual(status,'503 Service Unavailable')
            self.assertNotIn(b'abcd',data)
            events=[call.args[1] for call in self.cur.execute.call_args_list if 'INSERT INTO mobster_operator_audit' in call.args[0]]
            self.assertEqual(events[-1][1:3],('case_media_range_ready','denied'))
            self.assertEqual(events[-1][-3],self.ticket.request_id)
            self.assertIsNone(events[-1][5])

    def test_no_consumer_token_range_header_or_uncanonical_query(self):
        with patch.object(media,'configured',return_value=True),patch.object(media,'reserve') as reserve:
            self.assertEqual(self.raw(HTTP_AUTHORIZATION='Bearer '+self.token)[0],'401 Unauthorized')
            self.assertEqual(self.raw(HTTP_RANGE='bytes=2-5')[0],'400 Bad Request')
            self.assertEqual(self.raw(query=self.query+'&download=true')[0],'400 Bad Request')
            reserve.assert_not_called()

    def test_grant_requires_exact_one_use_stepup(self):
        path=self.path+'-grant';payload={'expectedRevision':0,'purpose':'review_reported_media'}
        with patch.object(media,'configured',return_value=True),patch.object(media,'issue',return_value={'caseId':str(self.ticket.case_id),'grantId':str(self.ticket.grant_id)}) as issue:
            self.assertEqual(self.raw(method='POST',path=path,query='',payload=payload)[0],'401 Unauthorized')
            self.sessions.consume_step_up.return_value=False
            self.assertEqual(self.raw(method='POST',path=path,query='',payload=payload,HTTP_X_MOBSTER_OPERATOR_STEP_UP=self.token)[0],'401 Unauthorized')
            issue.assert_not_called()
            self.sessions.consume_step_up.return_value=True
            self.assertEqual(self.raw(method='POST',path=path,query='',payload=payload,HTTP_X_MOBSTER_OPERATOR_STEP_UP=self.token)[0],'200 OK')
            issue.assert_called_once_with(self.db,self.admission,self.ticket.case_id,0)

    def test_media_confirmation_separate_stepup_and_trusted_audit(self):
        path=self.path+'-confirm'
        payload={'expectedRevision':0,'grantId':str(self.ticket.grant_id),'rangeId':str(self.ticket.request_id),'purpose':'confirm_reviewed_media'}
        result={'caseId':str(self.ticket.case_id),'grantId':str(self.ticket.grant_id),'rangeId':str(self.ticket.request_id),'revision':0}
        with patch.object(media,'configured',return_value=True),patch.object(media,'confirm',return_value=result) as confirm:
            self.sessions.consume_step_up.return_value=False
            self.assertEqual(self.raw(method='POST',path=path,query='',payload=payload,HTTP_X_MOBSTER_OPERATOR_STEP_UP=self.token)[0],'401 Unauthorized')
            confirm.assert_not_called()
            self.sessions.consume_step_up.return_value=True
            self.assertEqual(self.raw(method='POST',path=path,query='',payload=payload,HTTP_X_MOBSTER_OPERATOR_STEP_UP=self.token)[0],'200 OK')
            confirm.assert_called_once_with(self.db,self.admission,self.ticket.case_id,0,self.ticket.grant_id,self.ticket.request_id)
            event=self.cur.execute.call_args.args[1]
            self.assertEqual(event[1:3],('case_media_review_confirmed','success'))
            self.assertEqual(event[-3],self.ticket.request_id)
