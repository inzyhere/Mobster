"""Exercise the actual creator control path with a scripted database; never publish media."""
import io
import json
import os
import unittest
from backend.tests.live_env import isolated_live_environment
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

from backend.mobster.native_live_control import (
    LiveRoomControl, LiveNotFound, LiveConflict, cleanup_ephemeral, ephemeral_camera_room,
    ephemeral_viewers, room_eligibility, ephemeral_viewer_allowed,
)
from backend.mobster.live_publisher_guard import guarded_config, PublisherGuard, GuardedObserver
from backend.mobster.native_live_grants import LiveGrantService

ROOM="11111111-1111-4111-8111-111111111111"
SESSION="55555555-5555-4555-8555-555555555555"
SESSION_TOKEN="s"*43
OWNER="22222222-2222-4222-8222-222222222222"
VIEWER="33333333-3333-4333-8333-333333333333"
CONTENT="44444444-4444-4444-8444-444444444444"
NOW=datetime(2026,12,26,tzinfo=timezone.utc)
FLAGS={flag: "true" for flag in ("MOBSTER_NATIVE_EPHEMERAL_LIVE_ENABLED",
    "MOBSTER_NATIVE_LIVE_ENABLED","MOBSTER_NATIVE_LIVE_CONTROL_ENABLED",
    "MOBSTER_NATIVE_LIVE_GRANTS_ENABLED","MOBSTER_NATIVE_LIVE_PLAYBACK_ENABLED",
    "MOBSTER_NATIVE_CAMERA_PUBLISHER_ENABLED","MOBSTER_LIVE_PUBLISHER_GUARD_ENABLED",
    "MOBSTER_LIVE_PUBLISHER_TLS_ENABLED","MOBSTER_LIVE_HLS_EDGE_ENABLED")}
FLAGS.update(MOBSTER_NATIVE_EPHEMERAL_OWNER_ID=OWNER,MOBSTER_NATIVE_CAMERA_ROOM_ID=ROOM,
    MOBSTER_LIVE_ROOM_ID=ROOM,MOBSTER_NATIVE_LIVE_HLS_ROOM_ID=ROOM,
    MOBSTER_NATIVE_EPHEMERAL_VIEWER_IDS=VIEWER,
    MOBSTER_NATIVE_EPHEMERAL_CAPACITY_VERIFIED="true",MOBSTER_NATIVE_EPHEMERAL_MAX_VIEWERS="2")
PAYLOAD={"mode":"ephemeral_camera","title":"Test stream","rightsConfirmed":True}

class Connection:
    def __init__(self,rows=()):
        self.rows=iter(rows); self.calls=[]; self.commits=0; self.rowcount=1
    def cursor(self): return self
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def execute(self,sql,args=()): self.calls.append((sql,args))
    def fetchone(self): return next(self.rows)
    def commit(self): self.commits+=1
    def rollback(self): pass
    def close(self): pass

@isolated_live_environment
class EphemeralLiveTests(unittest.TestCase):
    def test_disabled_wrong_owner_and_missing_viewer_deny_before_db(self):
        for flags,owner in (({},OWNER),(FLAGS,VIEWER),(dict(FLAGS,MOBSTER_NATIVE_EPHEMERAL_VIEWER_IDS=""),OWNER)):
            with patch.dict(os.environ,flags,clear=True):
                db=Connection()
                with self.assertRaises(LiveNotFound):
                    LiveRoomControl(db).schedule(owner,PAYLOAD)
                self.assertFalse(db.calls)

    def test_create_no_asset_and_idempotent_retry(self):
        with patch.dict(os.environ,FLAGS,clear=True):
            db=Connection([(OWNER,NOW),None,None])
            result=LiveRoomControl(db).schedule(OWNER,PAYLOAD)
            self.assertEqual(result["roomId"],ROOM)
            self.assertEqual(result["roomState"],"scheduled")
            self.assertTrue(result["ephemeral"])
            self.assertEqual(datetime.fromisoformat(result["scheduledEnd"])-NOW,timedelta(minutes=10))
            self.assertIn("'live_session','video'",db.calls[3][0])
            self.assertNotIn("upload"," ".join(x[0] for x in db.calls))
            self.assertNotIn("storage"," ".join(x[0] for x in db.calls))
            self.assertNotIn("published",db.calls[3][0])
            existing=(ROOM,CONTENT,NOW,NOW+timedelta(minutes=10),"scheduled",None,None,0,None,None,PAYLOAD["title"],"signed_in")
            retry=Connection([(OWNER,NOW),existing])
            self.assertEqual(LiveRoomControl(retry).schedule(OWNER,PAYLOAD)["contentId"],CONTENT)
            self.assertEqual(len(retry.calls),2)

    def test_new_slot_available_even_with_previous_terminal_room(self):
        class DashboardConnection(Connection):
            def __init__(self, used):
                super().__init__([(OWNER,), (1,) if used else None])
                old="99999999-9999-4999-8999-999999999999"
                self.pages=iter([[(old,CONTENT,NOW,NOW+timedelta(minutes=10),"ended",
                    NOW,NOW,1,"end",NOW,"Old session","live_session")],[]])
            def fetchall(self): return next(self.pages)
        with patch.dict(os.environ,FLAGS,clear=True):
            unused=DashboardConnection(False)
            result=LiveRoomControl(unused).dashboard(OWNER)
            self.assertTrue(result["cameraCreationAvailable"])
            self.assertEqual(result["rooms"],[])
            self.assertEqual(unused.calls[-1][1],(ROOM,))
            self.assertFalse(LiveRoomControl(DashboardConnection(True)).dashboard(OWNER)["cameraCreationAvailable"])

    def test_unconfirmed_broadcast_denied(self):
        with patch.dict(os.environ,FLAGS,clear=True):
            db=Connection()
            with self.assertRaises(ValueError):
                LiveRoomControl(db).schedule(OWNER,dict(PAYLOAD,rightsConfirmed=False))
            self.assertFalse(db.calls)

    def test_camera_scope_does_not_open_general_discovery(self):
        with patch.dict(os.environ,FLAGS,clear=True):
            self.assertEqual(ephemeral_camera_room(OWNER),(ROOM,OWNER))
            self.assertEqual(ephemeral_viewers(),{OWNER,VIEWER})
            self.assertIn("live_session",room_eligibility(viewer=VIEWER,viewer_scoped=True,activation=True))
            self.assertNotIn("live_session",room_eligibility(viewer=None,viewer_scoped=True,activation=True))
            self.assertNotIn("live_session",room_eligibility(viewer=CONTENT,viewer_scoped=True,activation=True))

    def test_public_viewers_one_owner_no_legacy_catalogue(self):
        flags=dict(FLAGS, MOBSTER_NATIVE_LIVE_OWNER_PILOT_ONLY="true",
            MOBSTER_NATIVE_LIVE_PILOT_PUBLIC_VIEWERS="true",
            MOBSTER_NATIVE_EPHEMERAL_VIEWER_IDS="", MOBSTER_NATIVE_CAMERA_WSS_ENABLED="true")
        with patch.dict(os.environ,flags,clear=True):
            self.assertFalse(ephemeral_viewer_allowed(None))
            self.assertTrue(ephemeral_viewer_allowed(CONTENT))
            self.assertEqual(room_eligibility(viewer=None, viewer_scoped=True,activation=True),"FALSE")
            condition=room_eligibility(viewer=CONTENT,viewer_scoped=True,activation=True)
            self.assertIn("live_session",condition)
            self.assertNotIn("catalogue_asset",condition)
            db=Connection()
            with self.assertRaises(LiveNotFound):
                LiveRoomControl(db).schedule(OWNER,{"roomId":ROOM,"contentId":CONTENT,
                    "scheduledStart":NOW.isoformat(),"scheduledEnd":(NOW+timedelta(minutes=5)).isoformat()})
            with self.assertRaises(LiveNotFound):
                LiveRoomControl(db).schedule(VIEWER,PAYLOAD)
            with self.assertRaises(LiveNotFound):
                LiveGrantService(db).issue(VIEWER,ROOM,"publish",native_camera=True)
            with self.assertRaises(LiveNotFound):
                LiveGrantService(db).issue(OWNER,ROOM,"publish")
            self.assertFalse(db.calls)
            outsider = Connection([(VIEWER,)])
            self.assertFalse(LiveRoomControl(outsider).dashboard(VIEWER)["cameraCreationAvailable"])
            self.assertEqual(len(outsider.calls),1)
            with self.assertRaises(PermissionError):
                LiveRoomControl(Connection([None])).dashboard(VIEWER)
            room=LiveRoomControl(Connection([(OWNER,NOW),None,None])).schedule(OWNER,PAYLOAD)
            self.assertTrue(room["ephemeral"])
            pub=LiveGrantService(Connection([(ROOM,),(SESSION,),(NOW+timedelta(minutes=5),)])).issue(
                OWNER,ROOM,"publish",native_camera=True,session_token=SESSION_TOKEN)
            self.assertEqual(pub["publisherPolicy"],"native_wss_pilot")
            viewdb=Connection([(ROOM,), (SESSION,), (True,), (NOW+timedelta(minutes=2),)])
            view=LiveGrantService(viewdb).issue(CONTENT,ROOM,"view",session_token=SESSION_TOKEN)
            self.assertEqual(view["playbackPolicy"],"protected_hls")
            self.assertIn("account_block",viewdb.calls[0][0])
            self.assertIn("mobster_live_allowed",viewdb.calls[0][0])
            self.assertIn("FOR UPDATE OF r",viewdb.calls[0][0])
            self.assertIn("mobster_live_viewer_lease",viewdb.calls[2][0])
            self.assertEqual(viewdb.calls[2][1],(2,2,CONTENT,ROOM))
            self.assertIn("INSERT INTO mobster_live_viewer_lease",viewdb.calls[-1][0])
            checkdb=Connection([(CONTENT,NOW+timedelta(minutes=2))])
            self.assertTrue(LiveGrantService(checkdb).check(ROOM,"view",view["grant"])["allowed"])
            self.assertIn("account_block",checkdb.calls[0][0])
            for term in ("mobster_live_allowed","mobster_live_viewer_lease","s.revoked_at IS NULL"):
                self.assertIn(term,checkdb.calls[0][0])
            self.assertNotIn("g.account_id IN (",checkdb.calls[0][0])
            with self.assertRaises(PermissionError):
                LiveGrantService(Connection()).check(VIEWER,"publish",pub["grant"])

    def test_capacity_and_native_session_fail_closed_then_slot_denial(self):
        for key,value in (("MOBSTER_NATIVE_EPHEMERAL_CAPACITY_VERIFIED","false"),
                          ("MOBSTER_NATIVE_EPHEMERAL_MAX_VIEWERS","0"),
                          ("MOBSTER_NATIVE_EPHEMERAL_MAX_VIEWERS","21")):
            with patch.dict(os.environ,dict(FLAGS,**{key:value}),clear=True):
                self.assertIsNone(ephemeral_camera_room(OWNER))
                with self.assertRaises(LiveNotFound):
                    LiveRoomControl(Connection()).schedule(OWNER,PAYLOAD)
        with patch.dict(os.environ,FLAGS,clear=True):
            no_session=Connection([(ROOM,)])
            with self.assertRaises(PermissionError):
                LiveGrantService(no_session).issue(VIEWER,ROOM,"view")
            full=Connection([(ROOM,), (SESSION,), (False,)])
            with self.assertRaises(LiveConflict):
                LiveGrantService(full).issue(VIEWER,ROOM,"view",session_token=SESSION_TOKEN)
            self.assertEqual(len(full.calls),3)
            self.assertNotIn("INSERT INTO native_live_grant",full.calls[-1][0])
            expired=Connection([(ROOM,), (SESSION,), (True,), None])
            with self.assertRaises(PermissionError):
                LiveGrantService(expired).renew_view(VIEWER,ROOM,"a"*43,session_token=SESSION_TOKEN)
            self.assertIn("g.session_id=%s",expired.calls[-1][0])
            self.assertIn("l.expires_at>now()",expired.calls[-1][0])

    def test_owner_pilot_closed_audience_and_disabled_slot_fail_closed(self):
        flags=dict(FLAGS,MOBSTER_NATIVE_LIVE_OWNER_PILOT_ONLY="true")
        with patch.dict(os.environ,flags,clear=True):
            self.assertEqual(room_eligibility(viewer=CONTENT,viewer_scoped=True,activation=True),"FALSE")
            self.assertNotIn("catalogue_asset",room_eligibility(activation=True))
            db=Connection()
            with self.assertRaises(LiveNotFound):
                LiveGrantService(db).issue(CONTENT,ROOM,"view")
            self.assertFalse(db.calls)
        flags["MOBSTER_NATIVE_CAMERA_ROOM_ID"]=CONTENT
        with patch.dict(os.environ,flags,clear=True):
            self.assertEqual(room_eligibility(activation=True),"FALSE")

    def test_stalled_camera_heartbeat_cannot_revive_before_worker(self):
        with patch.dict(os.environ,FLAGS,clear=True):
            row=(ROOM,CONTENT,NOW-timedelta(minutes=3),NOW+timedelta(minutes=7),
                 "broadcasting",NOW-timedelta(minutes=2),NOW-timedelta(seconds=31),
                 1,"start",NOW-timedelta(seconds=31),True,NOW,NOW-timedelta(minutes=1),"live_session")
            db=Connection([row])
            with self.assertRaises(LiveConflict):
                LiveRoomControl(db).ingest(ROOM,{"action":"heartbeat","sequence":2,"observedAt":NOW.isoformat()})
            self.assertEqual(len(db.calls),1)

    def test_finish_and_timeout_cleanup(self):
        row=(ROOM,CONTENT,NOW,NOW+timedelta(minutes=10),"broadcasting",NOW,NOW,1,"start",NOW)
        db=Connection([row,("live_session",)])
        self.assertEqual(LiveRoomControl(db).owner_action(OWNER,ROOM,"finish")["roomState"],"ended")
        self.assertIn("UPDATE native_live_room",db.calls[-1][0])
        self.assertEqual(cleanup_ephemeral(db),1)
        self.assertIn("SKIP LOCKED",db.calls[-1][0])
        sql=Path("backend/migrations/101_ephemeral_live_session.sql").read_text()
        self.assertIn("publication_state IN ('draft','removed')",sql)
        self.assertIn("UPDATE native_live_grant SET revoked_at=now()",sql)

    def test_transport_no_archive_and_confirmed_missing_source(self):
        config=guarded_config(ROOM,"p"*43,"o"*43,"c"*43,tls=True)
        self.assertFalse(config["paths"][ROOM]["record"])
        self.assertFalse(config["playback"])
        self.assertEqual(config["hlsSegmentCount"],7)
        calls=[]
        def request(url,headers,payload=None):
            calls.append((url,payload))
            if "/paths/get/" in url: return 404,{}
            return 200,{"roomId":ROOM,"roomState":"ended"}
        guard=PublisherGuard(ROOM,"https://example.org","e"*43,"p"*43,"o"*43,"c"*43,request)
        worker=GuardedObserver(guard,"i"*43)
        worker.started=True
        with patch.dict(os.environ,FLAGS,clear=True):
            self.assertEqual(worker.tick(),"waiting_for_media")
            self.assertEqual(worker.tick(),"accepted")
        self.assertEqual(calls[-1][1]["action"],"end")

@isolated_live_environment
class EphemeralRouteTests(unittest.TestCase):
    def test_authenticated_create_http_route(self):
        from backend.mobster.http_api import FeedHttpApi
        def request(owner):
            db=Connection([(OWNER,NOW),None,None])
            app=FeedHttpApi(lambda:db,b"s"*32,lambda _:owner)
            payload=json.dumps(PAYLOAD).encode()
            env={"PATH_INFO":"/live/rooms","REQUEST_METHOD":"POST","QUERY_STRING":"",
                 "CONTENT_TYPE":"application/json","CONTENT_LENGTH":str(len(payload)),
                 "wsgi.input":io.BytesIO(payload),"HTTP_AUTHORIZATION":"Bearer "+"a"*43}
            statuses=[]
            with patch.dict(os.environ,FLAGS,clear=True):
                body=b"".join(app(env,lambda status,headers:statuses.append(status)))
            return statuses[0],json.loads(body),db
        status,body,db=request(OWNER)
        self.assertEqual(status,"200 OK")
        self.assertTrue(body["ephemeral"])
        self.assertEqual(db.commits,1)
        status,_,db=request(VIEWER)
        self.assertTrue(status.startswith("404"),status)
        self.assertFalse(db.calls)
