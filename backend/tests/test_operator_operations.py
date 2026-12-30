import datetime as dt
from unittest import TestCase
from unittest.mock import Mock,MagicMock,patch
import uuid
from mobster import operator_operations as ops
import test_operator_http as http_tests


class OperationsTests(TestCase):
    def test_capped_queue_age_and_unknown(self):
        with patch.object(ops,'_probe',return_value=[(1001,40)]):
            self.assertEqual(ops.queue_sample(Mock(),ops.QUEUES['uploadReady']),
                {'status':'observed','count':1000,'atLeast':True,'oldestSampleSeconds':40})
        with patch.object(ops,'_probe',return_value=[(0,0)]):
            self.assertIsNone(ops.queue_sample(Mock(),ops.QUEUES['uploadReady'])['oldestSampleSeconds'])
        with patch.object(ops,'_probe',side_effect=RuntimeError('unavailable')):
            self.assertEqual(ops.queue_sample(Mock(),ops.QUEUES['uploadReady'])['status'],'unknown')

    def test_app_reservations_not_billing_and_failed_probe_not_zero(self):
        with patch.object(ops,'limit',return_value=10),patch.object(ops,'_probe',return_value=[('story_ingress',14)]) as read:
            data=ops.budget_sample(Mock())
            self.assertEqual(data['story_ingress']['remaining'],0)
            self.assertEqual(data['story_egress']['reserved'],0)
            self.assertEqual(data['private_origin_operations']['unit'],'operations')
            self.assertEqual(set(read.call_args.args[2][0]),set(ops.RESOURCES))
        with patch.object(ops,'limit',return_value=0),patch.object(ops,'_probe',side_effect=RuntimeError):
            data=ops.budget_sample(Mock())
            self.assertEqual(data['story_ingress']['status'],'unknown')
            self.assertIsNone(data['story_ingress']['reserved'])
            self.assertFalse(data['story_ingress']['enabled'])

    def test_database_snapshot_does_not_claim_provider_or_http_cache(self):
        now=dt.datetime(2026,12,30,tzinfo=dt.timezone.utc)
        with patch.object(ops,'_probe',return_value=[(1,3,2,now)]):
            self.assertEqual(ops.database_cache_sample(Mock())['hitBasisPoints'],7500)
        with patch.object(ops,'_probe',return_value=[(0,0,1,now)]):
            self.assertIsNone(ops.database_cache_sample(Mock())['hitBasisPoints'])

    def test_probe_has_timeout_savepoint_and_static_select(self):
        db=MagicMock();cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=('0',);cur.fetchall.return_value=[(0,None)]
        result=ops.queue_sample(db,ops.QUEUES['uploadReady'])
        self.assertEqual(result['count'],0)
        self.assertIn("SET LOCAL statement_timeout='250ms'",[c.args[0] for c in cur.execute.call_args_list])
        db.transaction.assert_called_once()


class OperationsHttpTests(TestCase):
    setUp=http_tests.OperatorHttpTests.setUp
    call=http_tests.OperatorHttpTests.call
    def test_signed_aggregate_and_audit(self):
        headers={'HTTP_X_MOBSTER_OPERATOR_SIGNATURE':'c3ludGhldGlj','HTTP_X_MOBSTER_OPERATOR_CHALLENGE':'synthetic'}
        with patch.object(ops,'snapshot',return_value={'scope':'bounded_operations_aggregate'}) as snapshot:
            self.sessions.authorize_request.return_value=None
            self.assertEqual(self.call('/admin/operations',method='GET',authorization='Operator '+self.token,**headers)[0],'401 Unauthorized')
            snapshot.assert_not_called()
            self.sessions.authorize_request.return_value=Mock(account_id=uuid.uuid4(),session_id=uuid.uuid4())
            self.assertEqual(self.call('/admin/operations',method='GET',authorization='Operator '+self.token,**headers)[0],'200 OK')
            snapshot.assert_called_once_with(self.db)
            self.assertIn('operations_read',self.cur.execute.call_args.args[1])
            self.assertEqual(self.call('/admin/operations',method='GET',authorization='Operator '+self.token,
                             **(headers|{'QUERY_STRING':'sql=select','RAW_URI':'/v1/admin/operations?sql=select'}))[0],'400 Bad Request')
