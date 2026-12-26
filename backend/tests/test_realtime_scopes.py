import json
import unittest
from backend.tests.live_env import isolated_live_environment
from unittest.mock import MagicMock, patch

from backend.mobster import realtime_scopes as scopes
from backend.mobster.realtime_gateway import parse_resume, parse_scope_ack

ROOM="10000000-0000-4000-8000-000000000001"
OWNER="10000000-0000-4000-8000-000000000002"
OTHER="10000000-0000-4000-8000-000000000003"

def frame(value):
    return {"type":"websocket.receive","text":json.dumps(value)}

@isolated_live_environment
class RealtimeScopeTests(unittest.TestCase):
    def test_backward_compatible_resume(self):
        self.assertEqual(parse_resume(frame({"type":"resume","cursor":"5"})),("5",[]))

    def test_only_one_active_view(self):
        chat={"kind":"chat","id":ROOM}
        pulse={"kind":"pulse","id":ROOM}
        self.assertEqual(scopes.parse_scopes([chat,pulse]),[("chat",ROOM,None),("pulse",ROOM,None)])
        for invalid in ([chat,chat],[chat,dict(pulse,id=OTHER)],[chat,{"kind":"discussion","id":ROOM}],
                        [dict(chat,parentId=OTHER)],[{"kind":"raw","id":ROOM}], [chat,pulse,chat]):
            with self.assertRaises(ValueError):
                scopes.parse_scopes(invalid)

    def test_scope_ack_is_bound_to_scope_and_revision(self):
        sub=("discussion",ROOM,OTHER)
        stamp=scopes.revision({"available":True,"data":{"items":[]}})
        value={"type":"ack_scope","scope":scopes.public_scope(sub),"revision":stamp}
        parse_scope_ack(frame(value),sub,stamp)
        with self.assertRaises(ValueError):
            parse_scope_ack(frame(dict(value,revision="wrong")),sub,stamp)
        with self.assertRaises(ValueError):
            parse_scope_ack(frame(dict(value,scope={"kind":"discussion","id":ROOM})),sub,stamp)

    def test_revoked_session_never_reads_scope(self):
        db=MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value=None
        with patch.object(scopes,"discussion_snapshot") as read:
            with self.assertRaises(PermissionError):
                scopes.authorized_scope(lambda:db,b"x",OWNER,("discussion",ROOM,None))
            read.assert_not_called()
        db.rollback.assert_called_once()
        db.close.assert_called_once()

    @patch.dict("os.environ",{"MOBSTER_REALTIME_SCOPES_ENABLED":"true",
                              "MOBSTER_NATIVE_LIVE_CONTROL_ENABLED":"true",
                              "MOBSTER_NATIVE_PULSE_ENABLED":"true"})
    def test_pulse_observer_does_not_receive_hidden_expiry(self):
        db=MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value=(OWNER,)
        data={"items":[{"audienceVisible":False,"joined":False,"expiresAt":"private","momentId":ROOM},
                       {"audienceVisible":False,"joined":True,"expiresAt":"own","momentId":OTHER}]}
        with patch.object(scopes.NativePulse,"snapshot",return_value=data):
            result=scopes.authorized_scope(lambda:db,b"x",OWNER,("pulse",ROOM,None))
        self.assertNotIn("expiresAt",result["data"]["items"][0])
        self.assertEqual(result["data"]["items"][1]["expiresAt"],"own")

    @patch.dict("os.environ",{"MOBSTER_REALTIME_SCOPES_ENABLED":"true"})
    def test_denied_scope_returns_no_payload(self):
        db=MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value=(OWNER,)
        with patch.object(scopes,"discussion_snapshot",side_effect=ValueError("not eligible")):
            result=scopes.authorized_scope(lambda:db,b"x",OWNER,("discussion",ROOM,None))
        self.assertEqual(result,{"available":False})

    def test_revision_is_stable_and_bounded(self):
        self.assertEqual(scopes.revision({"a":1,"b":2}),scopes.revision({"b":2,"a":1}))
        with self.assertRaises(ValueError):
            scopes.revision({"data":"x"*262145})
