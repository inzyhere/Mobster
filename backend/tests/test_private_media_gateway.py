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
        self.api.connection_factory.side_effect=lambda:nullcontext(object())
        self.response=MagicMock()
        patcher=patch.dict(os.environ,{"MOBSTER_PRIVATE_ORIGINAL_GATEWAY_ENABLED":"true",
                                      "MOBSTER_PRIVATE_MEDIA_ORIGIN":"https://media.example"})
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
        with patch.object(g,"_authorize",side_effect=[grant,grant,None]) as guard:
            chunks=list(self.request())
            self.assertEqual(sum(map(len,chunks)),1024*1024)
            self.assertEqual(guard.call_count,3)
            self.assertTrue(body.closed)
        self.assertEqual(self.response.call_args.args[0],"200 OK")
        self.assertEqual(dict(self.response.call_args.args[1])["Cache-Control"],"private, no-store")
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
