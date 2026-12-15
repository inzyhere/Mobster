import unittest
from unittest.mock import MagicMock,patch
from backend.mobster.push_outbox import Job,claim,authorized_token,finish,retry_delay,process_one
from backend.mobster.push_transport import SendResult

JOB=Job("notice","binding","owner","lease",1)


class PushOutboxTests(unittest.TestCase):
    def setUp(self):
        self.db=MagicMock()
        self.cur=self.db.cursor.return_value.__enter__.return_value

    def test_claim_is_leased_and_recovers_crashes(self):
        self.cur.fetchone.return_value=("notice","binding","owner",2)
        job=claim(self.db)
        self.assertEqual(job.attempts,2)
        sql=self.cur.execute.call_args.args[0]
        self.assertIn("FOR UPDATE SKIP LOCKED",sql)
        self.assertIn("attempts<5",sql)
        self.assertIn("lease_until<=clock_timestamp()",sql)
        self.assertIn("attempts>=5",self.cur.execute.call_args_list[0].args[0])

    def test_authorization_reuses_visibility_and_current_binding(self):
        self.cur.fetchone.return_value=None
        self.assertIsNone(authorized_token(self.db,JOB))
        sql,params=self.cur.execute.call_args.args
        for predicate in ("n.read_at IS NULL","pref.push_enabled","account_block",
                          "s.revoked_at IS NULL","q.lease_id=%s","q.expires_at>clock_timestamp()"):
            self.assertIn(predicate,sql)
        self.assertEqual(params,("notice","binding","lease","owner","owner"))

    def test_unregistered_only_removes_exact_binding(self):
        self.cur.fetchone.return_value=("binding",)
        self.assertTrue(finish(self.db,JOB,"unregistered"))
        self.assertEqual(self.cur.execute.call_args.args,
            ("DELETE FROM mobster_push_device WHERE binding_id=%s",("binding",)))

    def test_stale_lease_cannot_revoke(self):
        self.cur.fetchone.return_value=None
        self.assertFalse(finish(self.db,JOB,"unregistered"))
        self.assertEqual(self.cur.execute.call_count,1)

    def test_retry_backoff_respects_provider(self):
        self.assertGreaterEqual(retry_delay(1,900),900)
        self.cur.fetchone.return_value=("binding",)
        finish(self.db,JOB,"retry",120)
        args=self.cur.execute.call_args.args[1]
        self.assertIsNone(args[0])
        self.assertGreaterEqual(args[2],120)

    def test_extreme_retry_after_never_overflows_sql_interval(self):
        self.cur.fetchone.return_value=("binding",)
        finish(self.db,JOB,"retry",10**30)
        sql,args=self.cur.execute.call_args.args
        self.assertIn("GREATEST(expires_at,clock_timestamp())",sql)
        self.assertEqual(args[2:4],(900,900))

    def test_last_retry_exhausts_budget(self):
        self.cur.fetchone.return_value=("binding",)
        finish(self.db,Job("notice","binding","owner","lease",5),"retry")
        self.assertEqual(self.cur.execute.call_args.args[1][0],"exhausted")

    @patch("backend.mobster.push_outbox.finish",return_value=True)
    @patch("backend.mobster.push_outbox.authorized_token",return_value=None)
    @patch("backend.mobster.push_outbox.claim",return_value=JOB)
    def test_suppressed_job_never_calls_transport(self,claim_mock,auth_mock,finish_mock):
        connect=MagicMock()
        transport=MagicMock()
        self.assertEqual(process_one(connect,transport),"suppressed")
        transport.send.assert_not_called()
        self.assertEqual(finish_mock.call_args.args[2],"suppressed")

    @patch("backend.mobster.push_outbox.finish",return_value=True)
    @patch("backend.mobster.push_outbox.authorized_token",return_value="token")
    @patch("backend.mobster.push_outbox.claim",return_value=JOB)
    def test_transport_outcome_persisted(self,claim_mock,auth_mock,finish_mock):
        connect=MagicMock()
        transport=MagicMock()
        transport.send.return_value=SendResult("accepted")
        self.assertEqual(process_one(connect,transport),"accepted")
        transport.send.assert_called_once_with("token","notice","binding")
        self.assertEqual(finish_mock.call_args.args[2],"accepted")
