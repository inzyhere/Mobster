import os
import unittest
import uuid
from datetime import datetime, timezone, timedelta
from unittest.mock import Mock, patch
from backend.mobster import live_rotation as r
from backend.mobster.native_live_control import LiveConflict, room_eligibility

EDGE=str(uuid.uuid4())
OTHER=str(uuid.uuid4())
ROOM=str(uuid.uuid4())
OWNER=str(uuid.uuid4())
NOW=datetime(2026,12,20,tzinfo=timezone.utc)
FLAGS={"MOBSTER_NATIVE_LIVE_ROTATION_ENABLED":"true","MOBSTER_NATIVE_LIVE_ROTATION_MAX_SESSIONS_PER_MONTH":"2",
       "MOBSTER_NATIVE_LIVE_ROTATION_MONTHLY_BUDGET_BYTES":str(r.ROOM_BYTES*2)}

class RotationTests(unittest.TestCase):
    def test_explicit_hard_limits_and_month_boundary(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertIsNone(r.limit())
        with patch.dict(os.environ,FLAGS,clear=True):
            self.assertEqual(r.limit(),2)
            cur=Mock()
            cur.fetchone.return_value=(1,)
            self.assertTrue(r.budget_available(cur,NOW))
            cur.fetchone.return_value=(2,)
            self.assertFalse(r.budget_available(cur,NOW))
            self.assertFalse(r.budget_available(cur,datetime(2026,12,31,23,55,tzinfo=timezone.utc)))
            with self.assertRaises(LiveConflict):r.reserve(cur,ROOM,NOW)
        for key,value in (("MOBSTER_NATIVE_LIVE_ROTATION_MAX_SESSIONS_PER_MONTH","21"),
                          ("MOBSTER_NATIVE_LIVE_ROTATION_MONTHLY_BUDGET_BYTES","1")):
            with patch.dict(os.environ,dict(FLAGS,**{key:value}),clear=True):
                self.assertIsNone(r.limit())

    def run_slot(self,row,payload,*,activated=True,budget=True):
        cur=Mock()
        with patch.dict(os.environ,FLAGS,clear=True),patch.object(r,"slot",return_value=row), \
             patch.object(r,"admissions",return_value=activated),patch.object(r,"budget_available",return_value=budget), \
             patch("backend.mobster.native_live_control.ephemeral_owner",return_value=OWNER):
            return r.edge_slot(cur,payload),cur

    def test_default_off_and_fresh_preparation(self):
        row=(None,None,None,None,None,None,NOW,False,None)
        result,cur=self.run_slot(row,{"edgeId":EDGE},activated=False)
        self.assertIsNone(result["roomId"]);cur.execute.assert_not_called()
        result,cur=self.run_slot(row,{"edgeId":EDGE})
        self.assertEqual(result["state"],"prepared");self.assertFalse(result["ready"])
        self.assertNotEqual(result["roomId"],ROOM)
        self.assertIn("ready_at=NULL",cur.execute.call_args.args[0])

    def test_claim_ready_and_only_prepared_release(self):
        prepared=(ROOM,EDGE,None,NOW,None,None,NOW,False,None)
        result,cur=self.run_slot(prepared,{"edgeId":EDGE,"readyRoomId":ROOM})
        self.assertTrue(result["ready"])
        self.assertIn("ready_at=COALESCE",cur.execute.call_args.args[0])
        with self.assertRaises(LiveConflict):self.run_slot(prepared,{"edgeId":OTHER})
        released,_=self.run_slot(prepared,{"edgeId":EDGE,"releasePreparedRoomId":ROOM})
        self.assertIsNone(released["roomId"])
        vanished=(ROOM,EDGE,NOW,NOW,None,None,NOW,True,None)
        with self.assertRaises(LiveConflict):self.run_slot(vanished,{"edgeId":EDGE})
        with self.assertRaises(LiveConflict):self.run_slot(vanished,{"edgeId":EDGE,"releasePreparedRoomId":ROOM})

    def test_no_takeover_until_verified_cleanup_then_new_uuid(self):
        terminal=(ROOM,EDGE,NOW,NOW-timedelta(seconds=90),"ended",None,NOW,True,None)
        with self.assertRaises(LiveConflict):self.run_slot(terminal,{"edgeId":OTHER})
        current,_=self.run_slot(terminal,{"edgeId":EDGE})
        self.assertEqual(current["roomId"],ROOM)
        acked=(*terminal[:5],NOW,*terminal[6:])
        result,_=self.run_slot(acked,{"edgeId":EDGE})
        self.assertNotEqual(result["roomId"],ROOM)
        self.assertEqual(result["state"],"prepared")
        result,_=self.run_slot(acked,{"edgeId":EDGE},budget=False)
        self.assertIsNone(result["roomId"])

    def test_terminal_receipt_survives_metadata_purge_and_disabling_idle_releases(self):
        gone=(ROOM,EDGE,NOW,NOW,None,None,NOW,True,NOW)
        result,_=self.run_slot(gone,{"edgeId":EDGE})
        self.assertNotEqual(result["roomId"],ROOM)
        result,_=self.run_slot(gone,{"edgeId":EDGE},activated=False)
        self.assertIsNone(result["roomId"])
        prepared=(ROOM,EDGE,NOW,NOW,None,None,NOW,False,None)
        result,cur=self.run_slot(prepared,{"edgeId":EDGE},activated=False)
        self.assertIsNone(result["roomId"])
        self.assertIn("cleaned_at=NULL",cur.execute.call_args.args[0])

    def test_stale_prepared_uuid_can_be_replaced_but_never_admitted_room(self):
        stale=(ROOM,EDGE,NOW,NOW-timedelta(seconds=31),None,None,NOW,False,None)
        result,_=self.run_slot(stale,{"edgeId":OTHER})
        self.assertNotEqual(result["roomId"],ROOM)
        stale_active=(*stale[:4],"broadcasting",None,NOW,True,None)
        with self.assertRaises(LiveConflict):self.run_slot(stale_active,{"edgeId":OTHER})

    def test_sql_room_admission_defaults_off(self):
        with patch.dict(os.environ,dict(FLAGS,MOBSTER_NATIVE_LIVE_OWNER_PILOT_ONLY="true"),clear=True), \
             patch("backend.mobster.native_live_control.ephemeral_owner",return_value=OWNER):
            self.assertEqual(room_eligibility(),"FALSE")
            self.assertIn("mobster_live_rotation_slot",room_eligibility(activation=True))
