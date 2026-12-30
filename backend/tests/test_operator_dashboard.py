import datetime as dt
import unittest
import uuid
from unittest.mock import MagicMock,Mock,patch
from mobster import operator_dashboard as dashboard
from mobster.operator_http import OperatorHttp
from backend.tests import test_operator_http as http_tests


class OperatorDashboardTests(unittest.TestCase):
    def test_case_cursor_roundtrip_rejects_noncanonical_and_unknown_queries(self):
        stamp=dt.datetime(2026,1,1,tzinfo=dt.timezone.utc)
        case=uuid.uuid4()
        cursor=dashboard._cursor(stamp,case)
        self.assertEqual(dashboard.case_query('state=pending&limit=10&cursor='+cursor),
                         {'state':'pending','limit':10,'cursor':(stamp,case)})
        for query in ('state=all','limit=0','limit=51','limit=01','limit=10&limit=9','q=anything',
                      'cursor=garbage','state=pending%20','limit=1&','limit=1;cursor=x'):
            with self.subTest(query=query),self.assertRaises(ValueError):
                dashboard.case_query(query)

    def test_list_and_detail_emit_scoped_metadata_not_evidence(self):
        connection=MagicMock();cur=connection.cursor.return_value.__enter__.return_value
        owner=Mock(account_id=uuid.uuid4())
        stamp=dt.datetime(2026,1,1,tzinfo=dt.timezone.utc)
        case=uuid.uuid4();content=uuid.uuid4()
        row=(case,content,None,'rights','pending',stamp,0,'normal','open','video','published','approved','clean','cleared',None)
        cur.fetchall.return_value=[row,tuple([uuid.uuid4()]+list(row[1:]))]
        data=dashboard.list_cases(connection,owner,state='pending',limit=1,cursor=None)
        self.assertEqual(len(data['items']),1)
        self.assertEqual(data['items'][0]['caseId'],str(case))
        self.assertNotIn('contentId',data['items'][0])
        self.assertNotIn('body',data['items'][0])
        self.assertNotIn('reporterId',data['items'][0])
        self.assertEqual(dashboard._parse_cursor(data['nextCursor']),(stamp,case))
        query,args=cur.execute.call_args.args
        self.assertIn('r.reporter_id<>%s',query)
        self.assertIn("ci.visibility='public'",query)
        self.assertEqual(args[:3],(owner.account_id,)*3)
        self.assertEqual(args[-1],2)
        cur.fetchone.return_value=row
        detail=dashboard.case_detail(connection,owner,case)
        self.assertEqual(detail['contentId'],str(content))
        self.assertFalse(detail['evidenceAvailable'])
        cur.fetchone.return_value=None
        self.assertIsNone(dashboard.case_detail(connection,owner,case))

    def test_extra_safety_probes_are_aggregate_only_and_bounded(self):
        for key in ('externalCommentReports','retainedStoryReports','liveChatPendingMessages'):
            probe=dashboard._PROBES[key]
            self.assertIn('SELECT 1 FROM',probe)
            self.assertIn('LIMIT 1001',probe)
            self.assertNotIn('SELECT *',probe)
        self.assertNotIn("state='pending'",dashboard._PROBES['retainedStoryReports'])
        self.assertIn('t.native_content_id IS NULL',dashboard._PROBES['externalCommentReports'])

    def test_capped_probe_and_unknown(self):
        db=MagicMock();cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.side_effect=[('0',),(1001,)]
        self.assertEqual(dashboard._sample(db,dashboard._PROBES['contentReports']),
                         {'value':1000,'atLeast':True,'status':'observed'})
        cur.execute.side_effect=RuntimeError('unavailable')
        self.assertEqual(dashboard._sample(db,dashboard._PROBES['contentReports']),
                         {'value':None,'atLeast':False,'status':'unknown'})


class OperatorDashboardHttpTests(unittest.TestCase):
    setUp=http_tests.OperatorHttpTests.setUp
    call=http_tests.OperatorHttpTests.call
    def _headers(self):
        return {'HTTP_X_MOBSTER_OPERATOR_SIGNATURE':'c3ludGhldGlj','HTTP_X_MOBSTER_OPERATOR_CHALLENGE':'synthetic'}

    def test_dashboard_requires_signed_admission_and_audit(self):
        self.sessions.authorize_request.return_value=None
        with patch('mobster.operator_dashboard.overview') as overview:
            status,_=self.call('/admin/overview',method='GET',authorization='Operator '+self.token,**self._headers())
            self.assertEqual(status,'401 Unauthorized');overview.assert_not_called()
        admission=Mock(account_id=uuid.uuid4(),session_id=uuid.uuid4())
        self.sessions.authorize_request.return_value=admission
        with patch('mobster.operator_dashboard.overview',return_value={'observedAt':'synthetic'}) as overview:
            status,data=self.call('/admin/overview',method='GET',authorization='Operator '+self.token,**self._headers())
            self.assertEqual(status,'200 OK');self.assertEqual(data,{'observedAt':'synthetic'})
            overview.assert_called_once_with(self.db)
            self.assertIn('overview_read',self.cur.execute.call_args.args[1])
        self.consumer.assert_not_called()

    def test_case_query_signed_raw_target_and_case_read_audit(self):
        admission=Mock(account_id=uuid.uuid4(),session_id=uuid.uuid4())
        self.sessions.authorize_request.return_value=admission
        with patch('mobster.operator_dashboard.list_cases',return_value={'items':[]}) as listing:
            options=self._headers()|{'QUERY_STRING':'limit=10','RAW_URI':'/v1/admin/cases?limit=10'}
            status,_=self.call('/admin/cases',method='GET',authorization='Operator '+self.token,**options)
            self.assertEqual(status,'200 OK')
            self.assertEqual(self.sessions.authorize_request.call_args.kwargs['raw_target'],b'/v1/admin/cases?limit=10')
            listing.assert_called_once_with(self.db,admission,state='pending',limit=10,cursor=None)
            options['RAW_URI']='/v1/admin/cases?limit=20'
            self.assertEqual(self.call('/admin/cases',method='GET',authorization='Operator '+self.token,**options)[0],'400 Bad Request')
        case=uuid.uuid4()
        with patch('mobster.operator_dashboard.case_detail',return_value={'caseId':str(case)}) as detail:
            status,_=self.call('/admin/cases/'+str(case),method='GET',authorization='Operator '+self.token,**self._headers())
            self.assertEqual(status,'200 OK')
            detail.assert_called_once_with(self.db,admission,case)
            self.assertEqual(self.cur.execute.call_args.args[1][-3],case)
        with patch('mobster.operator_dashboard.case_detail',return_value=None):
            status,_=self.call('/admin/cases/'+str(case),method='GET',authorization='Operator '+self.token,**self._headers())
            self.assertEqual(status,'404 Not Found')
            self.assertIsNone(self.cur.execute.call_args.args[1][-3])
