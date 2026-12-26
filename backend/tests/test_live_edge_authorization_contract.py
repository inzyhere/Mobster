"""WSGI contract checks for typed trusted-edge authorization (no network or DB)."""
import io
import json
import unittest
from backend.tests.live_env import isolated_live_environment
from datetime import datetime, timezone, timedelta
from unittest.mock import patch

from backend.mobster.http_api import FeedHttpApi
from backend.mobster.native_live_grants import digest

ROOM="11111111-1111-4111-8111-111111111111"
OWNER="22222222-2222-4222-8222-222222222222"
TOKEN="a"*43
EDGE="e"*43

class Connection:
    def __init__(self):
        self.calls=[]
        self.commits=0
    def cursor(self): return self
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def execute(self,sql,params): self.calls.append((sql,params))
    def fetchone(self): return OWNER,datetime.now(timezone.utc)+timedelta(seconds=60)
    def commit(self): self.commits+=1
    def rollback(self): pass
    def close(self): pass

@isolated_live_environment
class EdgeAuthorizationContractTests(unittest.TestCase):
    def request(self,route,purpose,*,edge=EDGE,bearer=None):
        conn=Connection()
        def no_account_auth(token):
            self.fail("edge requests must never use account authentication")
        app=FeedHttpApi(lambda:conn,b"s"*32,no_account_auth)
        payload=json.dumps({"purpose":purpose,"grant":TOKEN}).encode()
        env={"PATH_INFO":"/live/control/rooms/"+ROOM+"/authorize"+route,
             "REQUEST_METHOD":"POST","QUERY_STRING":"","CONTENT_TYPE":"application/json",
             "CONTENT_LENGTH":str(len(payload)),"wsgi.input":io.BytesIO(payload),
             "HTTP_X_MOBSTER_LIVE_EDGE_TOKEN":edge}
        if bearer is not None: env["HTTP_AUTHORIZATION"]=bearer
        statuses=[]
        with patch.dict("os.environ",{"MOBSTER_NATIVE_LIVE_CONTROL_ENABLED":"true",
            "MOBSTER_NATIVE_LIVE_GRANTS_ENABLED":"true",
            "MOBSTER_NATIVE_LIVE_PLAYBACK_ENABLED":"true","MOBSTER_NATIVE_LIVE_HLS_ROOM_ID":ROOM,
            "MOBSTER_NATIVE_LIVE_EDGE_TOKEN":EDGE,"MOBSTER_NATIVE_LIVE_INGEST_TOKEN":"i"*43}):
            body=b"".join(app(env,lambda status,headers:statuses.append(status)))
        return statuses[0],json.loads(body),conn

    def test_typed_and_legacy_routes(self):
        for route,purpose in (("/publish","publish"),("/view","view"),("","view")):
            status,body,conn=self.request(route,purpose)
            self.assertEqual(status,"200 OK")
            self.assertEqual(body["purpose"],purpose)
            self.assertEqual(body["roomId"],ROOM)
            self.assertEqual(conn.calls[0][1],(ROOM,purpose,digest(TOKEN)))
            self.assertEqual(conn.commits,1)

    def test_cross_purpose_rejected_without_query(self):
        for route,purpose in (("/publish","view"),("/view","publish")):
            status,_,conn=self.request(route,purpose)
            self.assertTrue(status.startswith("400"),status)
            self.assertEqual(conn.calls,[])
            self.assertEqual(conn.commits,0)

    def test_edge_credentials_required_and_bearer_rejected(self):
        for kwargs in ({"edge":"x"*43},{"bearer":"Bearer "+TOKEN}):
            status,_,conn=self.request("/publish","publish",**kwargs)
            self.assertTrue(status.startswith("401"),status)
            self.assertEqual(conn.calls,[])
