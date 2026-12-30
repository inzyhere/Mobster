"""Disposable PostgreSQL + WSGI + actual files. No provider, production credentials or network."""
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import uuid
from unittest.mock import patch

from backend.mobster.http_api import FeedHttpApi
from backend.mobster.migrations import apply_migrations
from backend.mobster.ephemeral_reconciliation import reconcile
from backend.mobster.relationship_service import set_follow, set_block

DSN=os.environ.get("MOBSTER_EPHEMERAL_TEST_DATABASE_URL")
def new():
    return str(uuid.uuid4())


@unittest.skipUnless(DSN,"requires disposable PostgreSQL")
class SocialTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg.conninfo import conninfo_to_dict
        options=conninfo_to_dict(DSN)
        assert options["dbname"].startswith("ephemeral_") and options["host"].startswith("/")
        cls.schema="trial_"+uuid.uuid4().hex
        with psycopg.connect(DSN) as db:
            db.execute("CREATE SCHEMA "+cls.schema)
        cls.addClassCleanup(cls.teardown_schema)
        with cls.db() as db:
            apply_migrations(db)
        with cls.db() as db:
            apply_migrations(db)

    @classmethod
    def db(cls):
        import psycopg
        return psycopg.connect(DSN,options="-c search_path="+cls.schema+",public")

    @classmethod
    def teardown_schema(cls):
        import psycopg
        with psycopg.connect(DSN) as db:
            db.execute("DROP SCHEMA "+cls.schema+" CASCADE")

    def setUp(self):
        self.root=self.enterContext(tempfile.TemporaryDirectory())
        flags={f"MOBSTER_{x}_ENABLED":"true" for x in ("STORIES","STORY_UPLOAD","STORY_VIEWING","EPHEMERAL_CLEANUP",
            "EPHEMERAL_BUDGET_ENFORCEMENT","TEMPORARY_MEDIA_GATEWAY","ACCOUNT_PRIVACY","FOLLOW_APPROVAL","DM","DM_REVIEWED")}
        flags.update(MOBSTER_STORY_ROOT=self.root,MOBSTER_STORY_STORAGE_BYTES="100000000",
            MOBSTER_STORY_INGRESS_MONTHLY_BYTES="200000000",MOBSTER_STORY_EGRESS_MONTHLY_BYTES="200000000")
        self.enterContext(patch.dict(os.environ,flags))
        # Legacy admin-role feature-flow fixtures isolate the new runtime DB switch.
        # Restricted-role activation itself is tested separately.
        self.enterContext(patch("backend.mobster.story_service.active",return_value=True))
        self.author,self.viewer,self.other=[new() for _ in range(3)]
        self.tokens={}
        with self.db() as db:
            for owner in (self.author,self.viewer,self.other):
                db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)",(owner,"test_"+owner[:8]))
                token=new()
                self.tokens[owner]=token
                db.execute("""INSERT INTO fluxhub_auth_session(session_id,account_id,access_token_sha256,access_expires_at,step_up_at)
                   VALUES (%s,%s,%s,now()+interval '1 hour',now())""",(new(),owner,hashlib.sha256(token.encode()).digest()))
        self.api=FeedHttpApi(self.db,b'x'*32,lambda t: next((k for k,v in self.tokens.items() if v==t),None))

    def call(self,path,method="GET",data=None,actor=None,code=200,op=None,**headers):
        response=[]
        binary=isinstance(data,bytes)
        raw=data if binary else json.dumps(data or {}).encode()
        env={"PATH_INFO":path,"REQUEST_METHOD":method,"wsgi.input":io.BytesIO(raw),"CONTENT_LENGTH":str(len(raw)),
            "CONTENT_TYPE":"application/octet-stream" if binary else "application/json",
            "HTTP_AUTHORIZATION":"Bearer "+self.tokens.get(actor or self.author,"invalid"),
            "HTTP_IDEMPOTENCY_KEY":op or new(),**headers}
        result=b"".join(self.api(env,lambda s,h:response.append(s)))
        self.assertEqual(int(response[0][:3]),code,(path,result[:400]))
        return result if path.endswith("/media") else json.loads(result)

    def photo(self):
        from PIL import Image
        stream=io.BytesIO()
        Image.new("RGB",(12,17),"green").save(stream,"JPEG")
        return stream.getvalue()

    def stage(self,blobs):
        items=[dict(position=n,sizeBytes=len(b),mimeType=m,sha256=hashlib.sha256(b).hexdigest()) for n,(b,m) in enumerate(blobs)]
        body=dict(segments=items,audience="signed_in")
        op=new()
        batch=self.call("/stories/batches","POST",body,op=op,code=201)
        self.assertEqual(self.call("/stories/batches","POST",body,op=op),batch)
        self.call("/stories/batches","POST",dict(body,audience="followers"),op=op,code=409)
        return batch

    def send(self,u,b,code=200):
        route="/stories/uploads/"+u["uploadId"]
        for _ in range(2):
            self.call(route+"/chunk","POST",b,HTTP_X_PART_NUMBER="1")
        self.call(route+"/complete","POST",code=code)

    def test_order_integrity_range_expiry_and_purge(self):
        photo=self.photo()
        video=subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i","color=size=96x64:duration=1",
            "-c:v","libx264","-movflags","frag_keyframe+empty_moov","-f","mp4","pipe:1"])
        batch=self.stage([(video,"video/mp4"),(photo,"image/jpeg")])
        first,last=batch["uploads"]
        self.send(last,photo)
        base="/stories/batches/"+batch["batchId"]
        self.call(base+"/publish","POST",code=409)
        self.assertFalse(self.call("/stories/tray")["items"])
        self.send(first,video)
        with self.db() as db:
            reconcile(db)
        # A committed completion permits the worker to discard staging parts;
        # immutable verified bytes remain readable and publication retryable.
        for upload in (first,last):
            self.assertEqual(os.listdir(os.path.join(self.root,upload["uploadId"])),["verified"])
        self.assertTrue(all(u["verified"] and not u["parts"] for u in self.call(base)["uploads"]))
        result=self.call(base+"/publish","POST")
        self.assertEqual(result,self.call(base+"/publish","POST"))
        self.assertEqual([i["segmentId"] for i in self.call("/stories/creators/"+self.author,actor=self.viewer)["items"]],
            [first["segmentId"],last["segmentId"]])
        segment="/stories/segments/"+last["segmentId"]
        self.assertEqual(self.call(segment+"/media",actor=self.viewer,code=206,HTTP_RANGE="bytes=4-8"),photo[4:9])
        for _ in range(2):
            self.call(segment+"/view","POST",actor=self.viewer)
        self.assertEqual(len(self.call(segment+"/views")["items"]),1)
        self.call(segment+"/views",actor=self.viewer,code=404)
        self.call(base,"PATCH",dict(expectedRevision=1,audience="followers"))
        self.call(segment+"/media",actor=self.viewer,code=404)
        with self.db() as db:
            db.execute("""UPDATE mobster_story_batch SET published_at=now()-interval '24 hours',
                 expires_at=now() WHERE batch_id=%s""",(batch["batchId"],))
        self.call(segment+"/media",code=404)
        with self.db() as db:
            reconcile(db)
            reconcile(db)
        self.assertEqual(os.listdir(self.root),[])

    def test_auth_cancel_and_invalid(self):
        self.call("/stories/tray",actor="destroyed",code=401)
        bad=b"not a jpeg"
        batch=self.stage([(bad,"image/jpeg")])
        self.send(batch["uploads"][0],bad,415)
        route="/stories/batches/"+batch["batchId"]
        self.call(route,"DELETE",actor=self.viewer,code=404)
        with patch.dict(os.environ,{"MOBSTER_STORIES_ENABLED":"false"}):
            self.call(route,"DELETE")
        self.call(route+"/publish","POST",code=409)
        with self.db() as db:
            reconcile(db)
        self.assertFalse(os.listdir(self.root))

    def test_follow_approval_and_block(self):
        with self.db() as db:
            db.execute("INSERT INTO mobster_account_privacy(account_id,account_mode) VALUES (%s,'private')",(self.author,))
            request=set_follow(db,self.viewer,dict(targetId=self.author,following=True))
            self.assertEqual(request["relationshipState"],"requested")
            self.assertFalse(request["following"])
            self.assertNotIn("followerCount",request)
        self.assertEqual(len(self.call("/me/follow-requests")["items"]),1)
        with self.db() as db:
            set_block(db,self.author,dict(targetId=self.viewer,blocked=True))
        self.assertEqual(self.call("/me/follow-requests")["items"],[])
        self.call("/me/follow-requests/"+self.viewer+"/approve","POST",code=404)
        with self.db() as db:
            set_block(db,self.author,dict(targetId=self.viewer,blocked=False))
            set_follow(db,self.viewer,dict(targetId=self.author,following=True))
        self.call("/me/follow-requests/"+self.viewer+"/approve","POST")
        with self.db() as db:
            query="SELECT mobster_audience(%s,%s,'followers')"
            self.assertTrue(db.execute(query,(self.viewer,self.author)).fetchone()[0])
            set_block(db,self.author,dict(targetId=self.viewer,blocked=True))
            self.assertFalse(db.execute(query,(self.viewer,self.author)).fetchone()[0])

    def test_private_follow_receipt_replay_does_not_reapply_historical_intent(self):
        # Actual WSGI + PostgreSQL receipt storage, privacy, approve, cancel and block.
        flags = {"MOBSTER_LIBRARY_OUTBOX_ENABLED": "true", "MOBSTER_SOCIAL_OUTBOX_ENABLED": "true"}
        with self.db() as db:
            db.execute("INSERT INTO mobster_account_privacy(account_id,account_mode) VALUES (%s,'private')",
                       (self.author,))
        body = {"targetId": self.author, "following": True}
        key = new()
        with patch.dict(os.environ, flags):
            first = self.call("/me/follow", "POST", body, actor=self.viewer, op=key)
            self.assertEqual(first, dict(targetId=self.author, following=False, relationshipState="requested"))
            pending = self.call("/me/follow", "POST", body, actor=self.viewer, op=key)
            self.assertEqual(pending, dict(first, receiptReplayed=True))
            self.assertEqual(len(self.call("/me/follow-requests")["items"]), 1)
            self.call("/me/follow-requests/" + self.viewer + "/approve", "POST")
            approved = self.call("/me/follow", "POST", body, actor=self.viewer, op=key)
            self.assertEqual(approved, dict(targetId=self.author, following=True, receiptReplayed=True))
            # A newer cancellation on a second client must not be undone by
            # replaying the original acknowledged follow request.
            remove = dict(body, following=False)
            cancel_key = new()
            self.call("/me/follow", "POST", remove, actor=self.viewer, op=cancel_key)
            cancelled = self.call("/me/follow", "POST", body, actor=self.viewer, op=key)
            self.assertEqual(cancelled, dict(targetId=self.author, following=False, receiptReplayed=True))
            self.call("/me/follow", "POST", remove, actor=self.viewer, op=key, code=409)
            # A distinct later intent may request again; an older cancellation
            # is acknowledged but must not clear that pending request.
            self.call("/me/follow", "POST", body, actor=self.viewer, op=new())
            newer = self.call("/me/follow", "POST", remove, actor=self.viewer, op=cancel_key)
            self.assertEqual(newer, dict(first, receiptReplayed=True))
            with self.db() as db:
                set_block(db, self.author, dict(targetId=self.viewer, blocked=True))
            blocked = self.call("/me/follow", "POST", body, actor=self.viewer, op=key)
            self.assertEqual(blocked, dict(targetId=self.author, following=False, receiptReplayed=True))
            self.assertEqual(self.call("/me/follow-requests")["items"], [])
            with self.db() as db:
                stored = db.execute("SELECT result FROM mobster_library_mutation_receipt "
                                    "WHERE account_id=%s AND mutation_id=%s", (self.viewer, key)).fetchone()[0]
                self.assertEqual(stored, first)
                self.assertEqual(db.execute("SELECT count(*) FROM account_follow WHERE "
                    "follower_account_id=%s AND followed_account_id=%s",(self.viewer,self.author)).fetchone()[0],0)

    def test_follow_inbox_seek_keeps_tie_order_after_new_request_and_delete(self):
        from urllib.parse import urlencode
        from datetime import datetime, timezone
        fixed = datetime(2026,1,1,tzinfo=timezone.utc)
        ordered = sorted([self.viewer,self.other])
        with self.db() as db:
            for requester in ordered:
                db.execute("""INSERT INTO mobster_follow_request(requester_id,recipient_id,created_at)
                    VALUES(%s,%s,%s)""",(requester,self.author,fixed))
        with patch.dict(os.environ, {"MOBSTER_FOLLOW_INBOX_SEEK_ENABLED":"true"}):
            first = self.call("/me/follow-requests", QUERY_STRING="cursorVersion=2&limit=1")
            self.assertEqual(first["items"][0]["accountId"],ordered[0])
            token=first["nextCursor"]
            self.assertTrue(token.startswith("fi2."))
            # A different viewer must not consume the issued cursor.
            self.call("/me/follow-requests", actor=self.viewer, code=400,
                      QUERY_STRING=urlencode(dict(cursorVersion=2,limit=1,cursor=token)))
            with self.db() as db:
                late=new()
                db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES(%s,%s)",
                           (late,"late_"+late[:8]))
                db.execute("""INSERT INTO mobster_follow_request(requester_id,recipient_id,created_at)
                    VALUES(%s,%s,statement_timestamp()+interval '1 second')""",(late,self.author))
                db.execute("DELETE FROM mobster_follow_request WHERE requester_id=%s AND recipient_id=%s",
                           (ordered[0],self.author))
            # Continue with the same opaque token despite flag rollback.
            with patch.dict(os.environ,{"MOBSTER_FOLLOW_INBOX_SEEK_ENABLED":"false"}):
                tail=self.call("/me/follow-requests",
                    QUERY_STRING=urlencode(dict(cursorVersion=2,limit=1,cursor=token)))
            self.assertEqual([item["accountId"] for item in tail["items"]],[ordered[1]])
            self.assertIsNone(tail["nextCursor"])
            with self.db() as db:
                set_block(db,self.author,dict(targetId=ordered[1],blocked=True))
            denied=self.call("/me/follow-requests",
                QUERY_STRING=urlencode(dict(cursorVersion=2,limit=1,cursor=token)))
            self.assertEqual(denied,{"items":[],"nextCursor":None})

    def test_physical_storage_budget_accounts_for_assembly_copy(self):
        photo=self.photo()
        request=dict(audience="signed_in",segments=[dict(position=0,sizeBytes=len(photo),
            mimeType="image/jpeg",sha256=hashlib.sha256(photo).hexdigest())])
        # Final bytes alone fit; parts plus assembly scratch do not.
        with patch.dict(os.environ,{"MOBSTER_STORY_STORAGE_BYTES":str(2*len(photo)-1)}):
            self.call("/stories/batches","POST",request,code=429)
        self.assertFalse(os.listdir(self.root))

    def test_private_mode_requires_verified_existing_content_delivery(self):
        self.call("/me/privacy","PATCH",dict(accountMode="private",allowMessageRequests=True,
                  expectedRevision=0),code=503)
        self.assertEqual(self.call("/me/privacy")["accountMode"],"public")

    def test_making_private_public_approves_pending_but_keeps_existing(self):
        with self.db() as db:
            set_follow(db,self.other,dict(targetId=self.author,following=True))
            db.execute("INSERT INTO mobster_account_privacy(account_id,account_mode) VALUES (%s,'private')",(self.author,))
            set_follow(db,self.viewer,dict(targetId=self.author,following=True))
        self.assertEqual(len(self.call("/me/follow-requests")["items"]),1)
        self.call("/me/privacy","PATCH",dict(accountMode="public",allowMessageRequests=True,expectedRevision=0))
        with self.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM account_follow WHERE followed_account_id=%s",(self.author,)).fetchone()[0],2)
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_follow_request WHERE recipient_id=%s",(self.author,)).fetchone()[0],0)
        self.assertEqual(self.call("/me/follow-requests")["items"],[])

    def test_b2_storage_version_receipts_and_two_phase_purge(self):
        # Synthetic media, the provider never leaves this process. Actual
        # PostgreSQL independently commits each provider call reservation.
        from backend.tests.test_story_b2_storage import FakeB2
        from backend.mobster.story_b2_storage import B2StoryStore
        from backend.mobster.story_b2_budget import RESOURCES
        flags={"MOBSTER_STORY_STORAGE_PROVIDER":"story_b2",
               "MOBSTER_STORY_B2_VERIFIED_ENABLED":"true",
               "MOBSTER_STORY_PROVIDER_READ_MONTHLY_BYTES":"200000000"}
        flags.update({f"MOBSTER_STORY_B2_{r.upper()}_DAILY":"200000000" for r in RESOURCES})
        fake=FakeB2()
        store=B2StoryStore(fake,"fixture",budget_factory=self.db)
        self.enterContext(patch.dict(os.environ,flags))
        self.enterContext(patch("backend.mobster.story_service.open_store",return_value=store))
        self.enterContext(patch("backend.mobster.ephemeral_reconciliation.open_store",return_value=store))
        photo=self.photo()
        batch=self.stage([(photo,"image/jpeg")])
        up=batch["uploads"][0]
        route="/stories/uploads/"+up["uploadId"]
        fake.fail_upload_response=True
        self.call(route+"/chunk","POST",photo,HTTP_X_PART_NUMBER="1",code=503)
        fake.fail_upload_response=False
        self.send(up,photo)
        with self.db() as db:
            self.assertTrue(db.execute("SELECT provider_version FROM mobster_story_upload WHERE upload_id=%s",(up["uploadId"],)).fetchone()[0])
            row=db.execute("SELECT attempts FROM mobster_story_b2_write_attempt WHERE upload_id=%s AND object_part='1'",(up["uploadId"],)).fetchone()
            self.assertEqual(row[0],2)
        self.call("/stories/batches/"+batch["batchId"]+"/publish","POST")
        self.assertEqual(self.call("/stories/segments/"+up["segmentId"]+"/media",actor=self.viewer),photo)
        self.call("/stories/batches/"+batch["batchId"],"DELETE")
        self.call("/stories/segments/"+up["segmentId"]+"/media",actor=self.viewer,code=404)
        with self.db() as db:
            db.execute("UPDATE mobster_story_b2_write_attempt SET last_attempt_at=now()-interval '11 minutes' WHERE upload_id=%s",(up["uploadId"],))
            reconcile(db,budget_factory=self.db)
            self.assertFalse(fake.objects)
            first,purged=db.execute("SELECT provider_first_empty_at,purged_at FROM mobster_story_upload WHERE upload_id=%s",(up["uploadId"],)).fetchone()
            self.assertIsNotNone(first)
            self.assertIsNone(purged)
            db.execute("UPDATE mobster_story_upload SET provider_first_empty_at=now()-interval '11 minutes' WHERE upload_id=%s",(up["uploadId"],))
            db.execute("UPDATE mobster_ephemeral_cleanup SET next_attempt_at=now()-interval '1 minute' WHERE upload_id=%s",(up["uploadId"],))
        with self.db() as db:
            reconcile(db,budget_factory=self.db)
            self.assertIsNotNone(db.execute("SELECT purged_at FROM mobster_story_upload WHERE upload_id=%s",(up["uploadId"],)).fetchone()[0])
