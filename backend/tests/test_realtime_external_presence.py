import hashlib
import unittest
from unittest.mock import MagicMock, patch

from backend.mobster import realtime_scopes as scopes
from backend.mobster import realtime_presence as presence

OWNER="10000000-0000-4000-8000-000000000001"
ROOM="10000000-0000-4000-8000-000000000002"
NATIVE="abcdefghijk"
KEY="live_"+hashlib.sha256(("youtube\n"+NATIVE).encode()).hexdigest()
EXTERNAL={"kind":"external_pulse","id":KEY,"provider":"youtube","providerStreamId":NATIVE}

class ExternalRealtimeScopeTests(unittest.TestCase):
    def db(self,owner=OWNER):
        db=MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value=(owner,)
        return db

    def test_canonical_identity_and_one_active_view(self):
        parsed=scopes.parse_scopes([EXTERNAL])
        self.assertEqual(parsed,[("external_pulse",KEY,("youtube",NATIVE))])
        self.assertEqual(scopes.public_scope(parsed[0]),EXTERNAL)
        for invalid in ([dict(EXTERNAL,providerStreamId="ABCDEFGHIJK")],
                        [dict(EXTERNAL,provider="peertube")],
                        [dict(EXTERNAL,parentId=ROOM)],
                        [EXTERNAL,{"kind":"chat","id":ROOM}]):
            with self.assertRaises(ValueError):
                scopes.parse_scopes(invalid)

    @patch.dict("os.environ",{"MOBSTER_REALTIME_SCOPES_ENABLED":"true",
                              "MOBSTER_NATIVE_PULSE_ENABLED":"true",
                              "MOBSTER_EXTERNAL_PULSE_ENABLED":"true"})
    def test_ended_provider_no_snapshot_and_no_provider_io_for_revoked_token(self):
        sub=scopes.parse_scopes([EXTERNAL])[0]
        db=self.db()
        with patch.object(scopes,"verified_status",return_value="ended") as verify, \
             patch.object(scopes.ExternalPulse,"snapshot") as snap:
            self.assertEqual(scopes.authorized_scope(lambda:db,b"digest",OWNER,sub),{"available":False})
            snap.assert_not_called()
            verify.assert_called_once()
            db.cursor.return_value.__enter__.return_value.fetchone.return_value=None
            with self.assertRaises(PermissionError):
                scopes.authorized_scope(lambda:db,b"digest",OWNER,sub)
            verify.assert_called_once()

    @patch.dict("os.environ",{"MOBSTER_REALTIME_SCOPES_ENABLED":"true",
                              "MOBSTER_NATIVE_PULSE_ENABLED":"true",
                              "MOBSTER_EXTERNAL_PULSE_ENABLED":"true"})
    def test_verified_external_snapshot_reauthorizes_and_filters(self):
        first,second=self.db(),self.db()
        connect=MagicMock(side_effect=[first,second])
        data={"items":[{"audienceVisible":False,"joined":False,"expiresAt":"hidden"}]}
        with patch.object(scopes,"verified_status",return_value="live"), \
             patch.object(scopes.ExternalPulse,"snapshot",return_value=data):
            result=scopes.authorized_scope(connect,b"digest",OWNER,scopes.parse_scopes([EXTERNAL])[0])
        self.assertTrue(result["available"])
        self.assertNotIn("expiresAt",result["data"]["items"][0])
        self.assertEqual(connect.call_count,2)
        first.close.assert_called_once()
        second.close.assert_called_once()

class PresenceTests(unittest.TestCase):
    def test_floor_and_bands(self):
        for n in range(5):
            self.assertIsNone(presence.band(n))
        self.assertEqual(presence.band(5),{"minimum":5,"maximum":9})
        self.assertEqual(presence.band(9),presence.band(5))
        self.assertEqual(presence.band(10000),{"minimum":10000,"maximum":None})

    def test_refresh_is_account_scoped_and_caller_committed(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=(8,)
        creator="10000000-0000-4000-8000-000000000003"
        result=presence.refresh(db,OWNER,ROOM,creator)
        self.assertEqual(result,{"kind":"connected_mobster_accounts","band":{"minimum":5,"maximum":9}})
        self.assertEqual(cur.execute.call_args_list[0].args[1],(ROOM,OWNER))
        self.assertEqual(cur.execute.call_args_list[1].args[1],(ROOM,OWNER,creator,OWNER,creator))
        db.commit.assert_not_called()
