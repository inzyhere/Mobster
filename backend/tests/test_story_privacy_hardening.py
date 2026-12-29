"""Local filesystem and request-level regression checks without provider credentials."""
import hashlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from backend.mobster.account_privacy import requested
from backend.mobster.ephemeral_api import Problem
from backend.mobster.relationship_service import set_follow
from backend.mobster.social_mutation_receipts import change_once
from backend.mobster.story_service import available, handle, media, storage_ceiling, upload
from backend.mobster.temporary_media_store import FileStore, PART


class StoryHardening(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"MOBSTER_STORY_ROOT": self.root}))
        self.store = FileStore()
        self.enterContext(patch("backend.mobster.story_service.active",return_value=True))
        self.key = str(uuid.uuid4())

    def photo(self):
        from PIL import Image
        stream = io.BytesIO()
        Image.new("RGB", (10, 10), "blue").save(stream, "JPEG")
        return stream.getvalue()

    def test_verified_parts_discarded_only_after_completion(self):
        photo = self.photo()
        self.store.stage(self.key, 1, photo)
        folder = self.store.folder(self.key)
        with self.assertRaises(Problem):
            self.store.clear_parts(self.key)
        self.assertTrue((folder / "1").is_file())
        self.assertEqual(self.store.verify(self.key, 1, hashlib.sha256(photo).digest(), "image/jpeg"), 5000)
        # Verify retry before DB commit can recreate from the same parts.
        self.store.verify(self.key, 1, hashlib.sha256(photo).digest(), "image/jpeg")
        self.store.clear_parts(self.key)
        self.store.clear_parts(self.key)
        self.assertEqual([p.name for p in folder.iterdir()], ["verified"])
        self.assertEqual(self.store.read(self.key, 0, len(photo)), photo)
        self.store.remove(self.key)
        self.assertFalse(folder.exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires media validation tools")
    def test_real_single_segment_mp4_is_validated(self):
        video=subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i",
            "color=size=96x64:duration=1","-c:v","libx264","-movflags","frag_keyframe+empty_moov",
            "-f","mp4","pipe:1"])
        self.store.stage(self.key,1,video)
        duration=self.store.verify(self.key,1,hashlib.sha256(video).digest(),"video/mp4")
        self.assertTrue(1<=duration<=60000)
        self.store.clear_parts(self.key)
        self.assertEqual(self.store.read(self.key,0,len(video)),video)

    def test_story_media_range_no_store_and_recheck_each_chunk(self):
        data=b"x"*(512*1024)+b"y"*100
        folder=self.store.folder(self.key)
        folder.mkdir(mode=0o700)
        (folder/"verified").write_bytes(data)
        cur=MagicMock()
        cur.fetchone.return_value=(self.key,len(data),"image/jpeg","private_fs")
        api=MagicMock()
        gate=api.connection_factory.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        gate.fetchone.side_effect=[(1,),None]  # Revoked between two chunks.
        req=SimpleNamespace(owner=str(uuid.uuid4()),session=str(uuid.uuid4()),method="GET",api=api,env={})
        with patch("backend.mobster.story_service.charge") as charge:
            response=media(cur,req,str(uuid.uuid4()))
            start=MagicMock()
            body=b"".join(response(start))
        self.assertEqual(body,data[:512*1024])
        self.assertEqual(dict(start.call_args.args[1])["Cache-Control"],"private, no-store")
        charge.assert_called_once_with(cur,"story_egress",len(data))
        self.assertEqual(gate.execute.call_count,2)

    def test_database_disable_stops_inflight_stream(self):
        data=b"x"*(512*1024)+b"y"*100
        folder=self.store.folder(self.key)
        folder.mkdir(mode=0o700)
        (folder/"verified").write_bytes(data)
        cur=MagicMock()
        cur.fetchone.return_value=(self.key,len(data),"image/jpeg","private_fs")
        api=MagicMock()
        gate=api.connection_factory.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        gate.fetchone.return_value=(1,)
        req=SimpleNamespace(owner=str(uuid.uuid4()),session=str(uuid.uuid4()),method="GET",api=api,env={})
        with patch("backend.mobster.story_service.active",side_effect=[True,True,False]), \
                patch("backend.mobster.story_service.charge"):
            response=media(cur,req,str(uuid.uuid4()))
            body=b"".join(response(MagicMock()))
        self.assertEqual(body,data[:512*1024])
        self.assertEqual(gate.execute.call_count,1)

    def test_head_does_not_charge_or_stream(self):
        cur=MagicMock()
        cur.fetchone.return_value=(self.key,10,"image/jpeg","private_fs")
        req=SimpleNamespace(owner=str(uuid.uuid4()),method="HEAD",env={"HTTP_RANGE":"bytes=4-8"})
        with patch("backend.mobster.story_service.charge") as charge:
            response=media(cur,req,str(uuid.uuid4()))
            start=MagicMock()
            self.assertEqual(response(start),[])
        charge.assert_not_called()
        code, headers=start.call_args.args
        self.assertEqual(code,"206 Partial Content")
        self.assertEqual(dict(headers)["Content-Range"],"bytes 4-8/10")

    def test_digest_and_decode_failures_leave_no_assembly_copy(self):
        photo = self.photo()
        self.store.stage(self.key, 1, photo)
        folder = self.store.folder(self.key)
        for digest, mime, expected in ((b"x" * 32, "image/jpeg", 422),
                                       (hashlib.sha256(photo).digest(), "image/webp", 415)):
            with self.assertRaises(Problem) as problem:
                self.store.verify(self.key, 1, digest, mime)
            self.assertEqual(problem.exception.status, expected)
            self.assertEqual([p.name for p in folder.iterdir()], ["1"])

    def test_stage_rejects_oversized_parts_and_cleans_scratch(self):
        with self.assertRaises(Problem):
            self.store.stage(self.key, 1, b"x" * (PART + 1))
        with patch("backend.mobster.temporary_media_store.os.replace", side_effect=OSError("disk interrupted")):
            with self.assertRaises(OSError):
                self.store.stage(self.key, 1, b"x")
        self.assertFalse((self.store.folder(self.key) / "part.pending").exists())

    def test_invalid_storage_ceiling_disables_story_capabilities(self):
        flags = {f"MOBSTER_{name}_ENABLED": "true" for name in
                 ("STORIES", "STORY_VIEWING", "EPHEMERAL_BUDGET_ENFORCEMENT",
                  "TEMPORARY_MEDIA_GATEWAY", "EPHEMERAL_CLEANUP")}
        flags.update(MOBSTER_STORY_INGRESS_MONTHLY_BYTES="100", MOBSTER_STORY_EGRESS_MONTHLY_BYTES="100")
        with patch.dict(os.environ, flags):
            for invalid in ("0", "-1", "not numeric", "9" * 30):
                with patch.dict(os.environ, {"MOBSTER_STORY_STORAGE_BYTES": invalid}):
                    self.assertEqual(storage_ceiling(), 0)
                    self.assertFalse(available(MagicMock()))
            with patch.dict(os.environ, {"MOBSTER_STORY_STORAGE_BYTES": "100"}):
                self.assertTrue(available(MagicMock()))
                self.assertFalse(available())
                with patch("backend.mobster.story_service.active",return_value=False):
                    self.assertFalse(available(MagicMock()))

    def test_owner_can_delete_batch_during_storage_outage(self):
        actor = str(uuid.uuid4())
        req = SimpleNamespace(owner=actor, method="DELETE", route=["stories", "batches", self.key],
                              path=f"stories/batches/{self.key}")
        with patch("backend.mobster.story_service.available", return_value=False), \
             patch("backend.mobster.story_service.mutate", return_value={"state": "deleted"}) as remove:
            self.assertEqual(handle(MagicMock(), req), {"state": "deleted"})
            remove.assert_called_once()
        req.method = "POST"
        with patch("backend.mobster.story_service.available", return_value=False):
            with self.assertRaises(Problem) as ex:
                handle(MagicMock(), req)
            self.assertEqual(ex.exception.status, 503)

    def test_invalid_upload_action_is_rejected_before_database_access(self):
        cur = MagicMock()
        with self.assertRaises(Problem) as ex:
            upload(cur, MagicMock(), self.key, "unknown")
        self.assertEqual(ex.exception.status, 404)
        cur.execute.assert_not_called()


class FollowPrivacyHardening(unittest.TestCase):
    def setUp(self):
        self.owner, self.target = str(uuid.uuid4()), str(uuid.uuid4())
        self.connection = MagicMock()
        self.cur = self.connection.cursor.return_value.__enter__.return_value
        self.payload = {"targetId": self.target, "following": True}
        self.enterContext(patch.dict(os.environ, {"MOBSTER_ACCOUNT_PRIVACY_ENABLED": "true",
                                                  "MOBSTER_FOLLOW_APPROVAL_ENABLED": "true"}))

    def test_pending_follow_receipt_does_not_disclose_follower_count(self):
        self.cur.fetchone.return_value = (1,)
        with patch("backend.mobster.account_privacy.requested", return_value=True):
            result = set_follow(self.connection, self.owner, self.payload)
        self.assertEqual(result, {"targetId": self.target, "following": False,
                                  "relationshipState": "requested"})

    def test_follow_request_requires_approval_capability(self):
        self.cur.fetchone.side_effect = [(False, False), ("private", True, 1), None]
        with patch.dict(os.environ, {"MOBSTER_FOLLOW_APPROVAL_ENABLED": "false"}):
            with self.assertRaises(ValueError):
                requested(self.cur, self.owner, self.target, True)
        self.assertFalse(any("INSERT INTO mobster_follow_request" in call.args[0]
                             for call in self.cur.execute.call_args_list))

    def test_follow_receipts_accept_current_count_and_requested_state(self):
        def run_mutation(connection, account, namespace, payload, mutation, apply):
            return apply(), False
        for result in ({"targetId": self.target, "following": True, "followerCount": 4},
                       {"targetId": self.target, "following": False, "relationshipState": "requested"}):
            with patch("backend.mobster.social_mutation_receipts.mutation_receipt_once", side_effect=run_mutation):
                value, replay = change_once(self.connection, self.owner, "/me/follow", self.payload,
                                            str(uuid.uuid4()), lambda *args: result)
            self.assertEqual(value, result)
            self.assertFalse(replay)

    def test_privacy_revocation_hides_old_count_on_receipt_replay(self):
        result = {"targetId": self.target, "following": True, "followerCount": 9,
                  "relationshipState": "requested"}
        self.cur.fetchone.return_value = (False, False)
        with patch("backend.mobster.social_mutation_receipts.mutation_receipt_once", return_value=(result, True)):
            value, replay = change_once(self.connection, self.owner, "/me/follow", self.payload,
                                        str(uuid.uuid4()), MagicMock())
        self.assertTrue(replay)
        self.assertNotIn("followerCount", value)
        self.assertNotIn("relationshipState", value)
        self.assertFalse(value["following"])
        self.assertEqual(result["followerCount"], 9)
