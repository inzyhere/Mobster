import io
import os
import unittest
from contextlib import nullcontext
from unittest.mock import MagicMock, patch
from uuid import uuid4
from datetime import datetime, timezone
from backend.mobster import private_media_gateway as g


class OriginalGatewayTests(unittest.TestCase):
    def setUp(self):
        self.asset,self.viewer=map(str,(uuid4(),uuid4()))
        self.path=g.PREFIX+"catalogue_asset/"+self.asset+"/"+self.asset+"/video"
        self.api=MagicMock()
        self.api._account_id.return_value=self.viewer
        self.api._header.return_value="Bearer session"
        self.db=MagicMock()
        self.api.connection_factory.side_effect=lambda:nullcontext(self.db)
        budget=patch.object(g,"charge"); self.charge=budget.start(); self.addCleanup(budget.stop)
        self.response=MagicMock()
        patcher=patch.dict(os.environ,{"MOBSTER_PRIVATE_ORIGINAL_GATEWAY_ENABLED":"true",
                                      "MOBSTER_PRIVATE_MEDIA_ORIGIN":"https://media.example",
                                      "MOBSTER_PRIVATE_PROVIDER_READ_MONTHLY_BYTES":"10000000",
                                      "MOBSTER_PRIVATE_EGRESS_MONTHLY_BYTES":"10000000",
                                      "MOBSTER_PRIVATE_ORIGIN_OPERATIONS_MONTHLY_BYTES":"100"})
        patcher.start();self.addCleanup(patcher.stop)
    def request(self, **kwargs):
        return g.serve(self.api,dict(PATH_INFO=self.path, REQUEST_METHOD="GET",**kwargs),self.response)
    def test_url_is_not_authentication(self):
        self.api._account_id.return_value=None
        with patch.object(g,"_authorize") as guard:
            self.assertEqual(list(self.request()),[b""])
            guard.assert_not_called()
        self.assertEqual(self.response.call_args.args[0],"401 Unauthorized")
    def test_revoked_viewer_gets_no_bytes(self):
        with patch.object(g,"_authorize",return_value=None) as guard:
            self.assertEqual(list(self.request()),[b""])
            guard.assert_called_once()
        self.assertEqual(self.response.call_args.args[0],"404 Not Found")
    def test_exact_range_and_revocation_during_stream(self):
        size=2*1024*1024
        store=MagicMock()
        body=io.BytesIO(b"x"*size)
        store.client.get_object.return_value={"Body":body,"ContentLength":size}
        grant=(store,"private/key","sha256:"+("a"*64)+":etag:stamp","video/mp4",size)
        store.get_object_version.return_value=grant[2]
        with patch.object(g,"_authorize",side_effect=[grant,grant,None]) as guard:
            chunks=list(self.request())
            self.assertEqual(sum(map(len,chunks)),1024*1024)
            self.assertEqual(guard.call_count,3)
            self.assertTrue(body.closed)
        self.db.commit.assert_called_once()
        self.assertEqual([call.args[1:] for call in self.charge.call_args_list],
            [("private_provider_read",size),("private_egress",size),("private_origin_operations",2)])
        self.assertEqual(self.response.call_args.args[0],"200 OK")
        self.assertEqual(dict(self.response.call_args.args[1])["Cache-Control"],"private, no-store")
    def test_budget_exhaustion_denies_before_any_provider_read(self):
        from backend.mobster.ephemeral_api import Problem
        store=MagicMock()
        self.charge.side_effect=Problem(429,"budget_exhausted")
        grant=(store,"private/key","sha256:"+("a"*64)+":etag:stamp","video/mp4",20)
        with patch.object(g,"_authorize",return_value=grant):
            self.assertEqual(list(self.request()),[b""])
        self.assertEqual(self.response.call_args.args[0],"429 Too Many Requests")
        store.client.get_object.assert_not_called()
        store.get_object_version.assert_not_called()
        self.db.commit.assert_not_called()

    def test_missing_budget_disables_gateway(self):
        with patch.dict(os.environ,{"MOBSTER_PRIVATE_PROVIDER_READ_MONTHLY_BYTES":"0"}):
            self.assertFalse(g.available())
            self.assertEqual(list(self.request()),[b""])
        self.assertEqual(self.response.call_args.args[0],"404 Not Found")

    def test_bad_range(self):
        with patch.object(g,"_authorize",return_value=(None,None,None,"video/mp4",20)):
            self.assertEqual(list(self.request(HTTP_RANGE="bytes=3-4,8-9")),[b""])
        self.assertEqual(self.response.call_args.args[0],"416 Range Not Satisfiable")
    def test_drain_must_expire(self):
        cur=MagicMock()
        until=datetime.now(timezone.utc)
        cur.fetchone.return_value=(until,False)
        self.assertEqual(g.start_drain(cur,self.viewer),until.isoformat())
        self.assertIn("900 seconds",cur.execute.call_args_list[0].args[0])
        cur.fetchone.return_value=(until,True)
        self.assertIsNone(g.start_drain(cur,self.viewer))

    def test_privacy_guard_remains_active_without_feature_flags(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.side_effect=[[(self.viewer,)],[]]
        with patch.dict(os.environ,{},clear=True):
            self.assertTrue(g.protected_asset(db,self.asset))
        self.assertIn("FOR SHARE",cur.execute.call_args_list[0].args[0])
        self.assertIn("mobster_private_media_transition",cur.execute.call_args_list[1].args[0])
