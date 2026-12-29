"""Migration and control/edge authorization integration using only a disposable PostgreSQL."""
import hashlib
import io
import json
import os
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import patch

from backend.mobster.http_api import FeedHttpApi
from backend.mobster.live_notifications import drain_live_notices
from backend.mobster.migrations import apply_migrations

DSN = os.environ.get("MOBSTER_EPHEMERAL_TEST_DATABASE_URL")


def uid():
    return str(uuid.uuid4())


@unittest.skipUnless(DSN, "requires disposable PostgreSQL")
class LivePilotPostgresTests(unittest.TestCase):
    def test_control_grants_capacity_private_audience_and_purge(self):
        import psycopg
        from backend.tests.live_activation_fixture import validate_dsn,runtime_login
        validate_dsn(DSN)
        schema = "live_trial_" + uuid.uuid4().hex
        with psycopg.connect(DSN) as db:
            db.execute("CREATE SCHEMA " + schema)

        def cleanup():
            with psycopg.connect(DSN) as db:
                db.execute("DROP SCHEMA " + schema + " CASCADE")
        def admin():
            return psycopg.connect(DSN, options="-c search_path=" + schema + ",public")

        with admin() as con:
            apply_migrations(con)
        db,drop_role=runtime_login(DSN,schema,admin)
        self.addCleanup(drop_role)
        self.addCleanup(cleanup)
        owner, viewer, outsider, room = (uid() for _ in range(4))
        tokens = {}
        with db() as con:
            for account in (owner, viewer, outsider):
                token = uid()
                tokens[account] = token
                con.execute("INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)",
                            (account, "trial_" + account[:8]))
                con.execute("""INSERT INTO fluxhub_auth_session(session_id,account_id,access_token_sha256,
                    access_expires_at) VALUES(%s,%s,%s,now()+interval '1 hour')""",
                    (uid(),account,hashlib.sha256(token.encode()).digest()))
            con.execute("INSERT INTO account_follow(follower_account_id,followed_account_id) VALUES(%s,%s)",
                        (viewer, owner))
        flags = {name:"true" for name in (
            "MOBSTER_NATIVE_EPHEMERAL_LIVE_ENABLED", "MOBSTER_NATIVE_LIVE_ENABLED",
            "MOBSTER_NATIVE_LIVE_CONTROL_ENABLED", "MOBSTER_NATIVE_LIVE_GRANTS_ENABLED",
            "MOBSTER_NATIVE_LIVE_PLAYBACK_ENABLED", "MOBSTER_NATIVE_CAMERA_PUBLISHER_ENABLED",
            "MOBSTER_LIVE_PUBLISHER_GUARD_ENABLED", "MOBSTER_LIVE_PUBLISHER_TLS_ENABLED",
            "MOBSTER_LIVE_HLS_EDGE_ENABLED", "MOBSTER_NATIVE_LIVE_OWNER_PILOT_ONLY",
            "MOBSTER_NATIVE_LIVE_PILOT_PUBLIC_VIEWERS", "MOBSTER_NATIVE_EPHEMERAL_CAPACITY_VERIFIED")}
        flags.update(MOBSTER_NATIVE_EPHEMERAL_MAX_VIEWERS="1",
            MOBSTER_NATIVE_EPHEMERAL_OWNER_ID=owner,
            MOBSTER_NATIVE_CAMERA_ROOM_ID=room, MOBSTER_LIVE_ROOM_ID=room,
            MOBSTER_NATIVE_LIVE_HLS_ROOM_ID=room,
            MOBSTER_NATIVE_LIVE_EDGE_TOKEN="e"*43,
            MOBSTER_NATIVE_LIVE_INGEST_TOKEN="i"*43)
        app = FeedHttpApi(db, b"x"*32, lambda token: next((a for a,t in tokens.items() if t==token),None))

        def call(route,payload,*,actor=None,expected=200,**headers):
            raw=json.dumps(payload).encode()
            status=[]
            env={"PATH_INFO":route, "REQUEST_METHOD":"POST","QUERY_STRING":"",
                 "CONTENT_TYPE":"application/json","CONTENT_LENGTH":str(len(raw)),
                 "wsgi.input":io.BytesIO(raw),**headers}
            if actor is not None:
                env["HTTP_AUTHORIZATION"]="Bearer "+tokens[actor]
            body=b"".join(app(env,lambda s,h:status.append(s)))
            self.assertEqual(int(status[0][:3]),expected,(route,body[:400]))
            return json.loads(body)

        with patch.dict(os.environ,flags):
            call("/live/rooms",{"mode":"ephemeral_camera","title":"Pilot","rightsConfirmed":True},actor=owner,expected=404)
            with admin() as con:
                con.execute("UPDATE mobster_feature_activation SET enabled=true,change_ref='disposable-live-ci' WHERE feature='live'")
            result=call("/live/rooms",{"mode":"ephemeral_camera","title":"Pilot","rightsConfirmed":True},actor=owner)
            content=result["contentId"]
            base="/live/rooms/"+room
            control="/live/control/rooms/"+room
            edge={"HTTP_X_MOBSTER_LIVE_EDGE_TOKEN":"e"*43}
            self.assertFalse(call(control+"/cleanup",{},**edge)["cleanupRequired"])
            call(control+"/cleanup",{"acknowledge":True},expected=409,**edge)
            pub=call(base+"/grants/publish/issue",{"mode":"native_camera"},actor=owner)["grant"]
            self.assertTrue(call(control+"/authorize/publish",{"purpose":"publish","grant":pub},**edge)["allowed"])
            call(control+"/events",{"action":"start","sequence":1,
                 "observedAt":datetime.now(timezone.utc).isoformat()},
                 HTTP_X_MOBSTER_INGEST_TOKEN="i"*43)
            first=call(base+"/grants/view/issue",{},actor=viewer)["grant"]
            self.assertTrue(call(control+"/authorize/view",{"purpose":"view","grant":first},**edge)["allowed"])
            call(base+"/grants/view/issue",{},actor=outsider,expected=409)
            call(base+"/grants/view/renew",{"grant":first},actor=viewer)
            # Only the real followed creator's current, playable room is notified.
            self.assertEqual(drain_live_notices(db),1)
            with db() as con:
                self.assertEqual(con.execute("""SELECT count(*) FROM mobster_notification
                    WHERE room_id=%s AND recipient_id=%s AND kind='creator_live'""",(room,viewer)).fetchone()[0],1)
                self.assertEqual(con.execute("SELECT count(*) FROM mobster_live_viewer_lease WHERE room_id=%s",(room,)).fetchone()[0],1)
                con.execute("INSERT INTO mobster_pulse_scope(scope_id,native_room_id) VALUES(%s,%s)",(room,room))
                con.execute("INSERT INTO mobster_realtime_room_presence(room_id,account_id,expires_at) VALUES(%s,%s,now()+interval '30 seconds')",(room,viewer))
            # A same-actor rotation cannot be revoked by the old token.
            second=call(base+"/grants/view/issue",{},actor=viewer)["grant"]
            old=call(base+"/grants/view/revoke",{"grant":first},actor=viewer)
            self.assertFalse(old["matched"])
            self.assertTrue(call(control+"/authorize/view",{"purpose":"view","grant":second},**edge)["allowed"])
            with db() as con:
                con.execute("INSERT INTO mobster_live_room_ban(room_id,account_id) VALUES(%s,%s)",(room,viewer))
            call(control+"/authorize/view",{"purpose":"view","grant":second},expected=401,**edge)
            call(base+"/grants/view/revoke",{"grant":second},actor=viewer)
            third=call(base+"/grants/view/issue",{},actor=outsider)["grant"]
            with db() as con:
                con.execute("INSERT INTO mobster_account_privacy(account_id,account_mode) VALUES(%s,'private')",(owner,))
            call(control+"/authorize/view",{"purpose":"view","grant":third},expected=401,**edge)
            call(base+"/grants/view/renew",{"grant":third},actor=outsider,expected=404)
            call(base+"/finish",{},actor=owner)
            self.assertTrue(call(control+"/cleanup",{},**edge)["cleanupRequired"])
            call(control+"/cleanup",{},actor=owner,expected=401)
            with patch.dict(os.environ,{"MOBSTER_NATIVE_LIVE_CONTROL_ENABLED":"false"}):
                self.assertTrue(call(control+"/cleanup",{"acknowledge":True},**edge)["acknowledged"])
                self.assertTrue(call(control+"/cleanup",{"acknowledge":True},**edge)["acknowledged"])
            with db() as con:
                self.assertIsNotNone(con.execute("SELECT acknowledged_at FROM mobster_live_edge_cleanup WHERE room_id=%s",(room,)).fetchone()[0])
            call(control+"/authorize/publish",{"purpose":"publish","grant":pub},expected=401,**edge)
            with db() as con:
                for table in ("native_live_grant","mobster_live_viewer_lease",
                              "mobster_live_invite","mobster_notification","mobster_live_notice_job","mobster_realtime_room_presence"):
                    self.assertEqual(con.execute("SELECT count(*) FROM "+table+" WHERE room_id=%s",(room,)).fetchone()[0],0)
                self.assertEqual(con.execute("SELECT count(*) FROM mobster_pulse_scope WHERE native_room_id=%s",(room,)).fetchone()[0],0)
                self.assertEqual(con.execute("""SELECT source_type,publication_state,availability_state
                    FROM content_item WHERE content_id=%s""",(content,)).fetchone(),("live_session","removed","deleted"))

            # Rotate using single prepared slot, separate UUIDs, and real WSGI auth.
            # The static room is already terminal and acknowledged above.
            flags2={"MOBSTER_NATIVE_CAMERA_WSS_ENABLED":"true","MOBSTER_NATIVE_LIVE_ROTATION_ENABLED":"true","MOBSTER_NATIVE_LIVE_ROTATION_MAX_SESSIONS_PER_MONTH":"2",
                    "MOBSTER_NATIVE_LIVE_ROTATION_MONTHLY_BUDGET_BYTES":str(2*416*1024*1024)}
            with patch.dict(os.environ,flags2):
                eid,other=uid(),uid()
                slot_path="/live/control/slot"
                call(slot_path,{"edgeId":eid},actor=owner,expected=401)
                current=call(slot_path,{"edgeId":eid},**edge)["roomId"]
                call(slot_path,{"edgeId":other},expected=409,**edge)
                payload={"mode":"ephemeral_camera","title":"Rotating","rightsConfirmed":True}
                call("/live/rooms",payload,actor=owner,expected=409)
                call(slot_path,{"edgeId":eid,"readyRoomId":current},**edge)
                call("/live/rooms",payload,actor=viewer,expected=404)
                self.assertEqual(call("/live/rooms",payload,actor=owner)["roomId"],current)
                base="/live/rooms/"+current
                control="/live/control/rooms/"+current
                pub=call(base+"/grants/publish/issue",{"mode":"native_camera"},actor=owner)["grant"]
                with admin() as con:
                    con.execute("UPDATE mobster_feature_activation SET enabled=false WHERE feature='live'")
                call(control+"/authorize/publish",{"purpose":"publish","grant":pub},expected=401,**edge)
                call(base+"/finish",{},actor=owner)
                call(control+"/cleanup",{"edgeId":other,"acknowledge":True},expected=404,**edge)
                self.assertEqual(call(slot_path,{"edgeId":eid},**edge)["roomId"],current)
                self.assertTrue(call(control+"/cleanup",{"edgeId":eid,"acknowledge":True},**edge)["acknowledged"])
                self.assertIsNone(call(slot_path,{"edgeId":eid},**edge)["roomId"])
                # An acknowledged edge can sleep through terminal metadata retention.
                # The durable slot receipt, not the deleted room, permits rotation.
                with admin() as con:
                    con.execute("DELETE FROM native_live_room WHERE room_id=%s",(current,))
                    self.assertIsNotNone(con.execute("SELECT cleaned_at FROM mobster_live_rotation_slot WHERE singleton").fetchone()[0])
                self.assertTrue(call(control+"/cleanup",{"edgeId":eid,"acknowledge":True},**edge)["acknowledged"])
                with admin() as con:
                    con.execute("UPDATE mobster_feature_activation SET enabled=true,change_ref='disposable-live-ci' WHERE feature='live'")
                new=call(slot_path,{"edgeId":eid},**edge)["roomId"]
                self.assertNotEqual(current,new)
                call(slot_path,{"edgeId":eid,"readyRoomId":new},**edge)
                self.assertEqual(call("/live/rooms",payload,actor=owner)["roomId"],new)
                base="/live/rooms/"+new
                control="/live/control/rooms/"+new
                call(base+"/finish",{},actor=owner)
                self.assertTrue(call(control+"/cleanup",{"edgeId":eid,"acknowledge":True},**edge)["acknowledged"])
                self.assertIsNone(call(slot_path,{"edgeId":eid},**edge)["roomId"])
                with db() as con:
                    self.assertEqual(con.execute("SELECT count(*) FROM mobster_live_rotation_reservation").fetchone()[0],2)
