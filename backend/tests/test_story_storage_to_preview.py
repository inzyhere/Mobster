"""No live API calls; only synthetic provider and generated media."""
import hashlib
import io
import os
import shutil
import subprocess
import unittest
import uuid
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
from PIL import Image
from backend.mobster.ephemeral_api import Problem
from backend.mobster.story_storage_to_preview import StorageToStoryPreview,encrypt,read_range,BLOCK,ciphertext_size
from backend.mobster.temporary_media_store import open_store


class Journal:
    def __init__(self):
        self.rows={}
    def create(self,r):
        key=(r.resource,r.part)
        assert key not in self.rows
        self.rows[key]=r
    def save(self,r):
        key=(r.resource,r.part)
        assert key in self.rows
        self.rows[key]=r
    def get(self,resource,part):
        return self.rows.get((resource,part))
    def list(self,resource):
        return [r for (key,_),r in self.rows.items() if key==resource]


class Vault:
    def __init__(self):
        self.keys={}
    def create(self,resource,part):
        identity=(resource,part)
        assert identity not in self.keys
        self.keys[identity]=os.urandom(32)
        return self.keys[identity]
    def get(self,resource,part):
        return self.keys.get((resource,part))
    def destroy(self,resource,part):
        self.keys.pop((resource,part),None)


class SyntheticTransport:
    def __init__(self):
        self.files={}
        self.staged={}
        self.calls=[]
        self.n=0
        self.fail_reserve=False
        self.fail_put=False
        self.fail_confirm=False
        self.bad_url=False
        self.recoverable=False

    def api(self,method,path,headers,body):
        self.calls.append((method,path))
        deadline=(datetime.now(timezone.utc)+timedelta(days=3)).isoformat()
        if path=="/file/reserve":
            self.n+=1
            file_id=f"F{self.n:08d}"
            self.files[file_id]=None
            if self.fail_reserve:
                raise Problem(503,"response_lost")
            return 201,{"success":True,"file":{"id":file_id,"expires_at":deadline},
                        "owner_token":"owner_v1_"+file_id}
        if path=="/upload/init":
            assert body["filename"].endswith(".bin") and body["content_type"]=="application/octet-stream"
            upload_url="https://r2.cloudflarestorage.com/fixture?upload=test"
            if self.bad_url:
                upload_url="https://evil.example/fixture?upload=test"
            return 200,{"success":True,"type":"single","upload_url":upload_url,
                        "headers":{"Host":["r2.cloudflarestorage.com"]},"r2_key":"staged-"+str(self.n)}
        if path=="/upload/confirm":
            file_id=body["file_id"]
            assert headers["X-Owner-Token"]=="owner_v1_"+file_id
            data=self.staged.pop(body["r2_key"])
            self.files[file_id]=data
            if self.fail_confirm:
                raise Problem(503,"response_lost")
            return 201,{"success":True,"file":{"id":file_id,"size":len(data),"expires_at":deadline},
                        "owner_token":"owner_v1_"+file_id}
        if method=="DELETE" and path.startswith("/file/"):
            file_id=path.split("/")[-1]
            assert headers["X-Owner-Token"]=="owner_v1_"+file_id
            if not self.recoverable:
                self.files.pop(file_id,None)
            return 200,{}
        raise AssertionError("Undocumented API route")

    def put(self,url,headers,body,length):
        assert url.startswith("https://r2.cloudflarestorage.com/")
        data=body.read()
        assert len(data)==length
        self.calls.append(("PUT","opaque"))
        self.staged["staged-"+str(self.n)]=data
        if self.fail_put:
            raise Problem(503,"response_lost")
        return 200

    def raw_range(self,file_id,token,offset,length):
        assert token=="owner_v1_"+file_id
        return self.files[file_id][offset:offset+length]

    def irreversible_purge_proof(self,row):
        # Explicit synthetic fact; no official wire endpoint claims this.
        return row.file_id not in self.files and row.r2_key not in self.staged


class StorageToTest(unittest.TestCase):
    def setUp(self):
        self.transport=SyntheticTransport()
        self.journal=Journal()
        self.vault=Vault()
        self.charged=[]
        self.store=StorageToStoryPreview(self.transport,self.journal,self.vault,
            lambda kind,count:self.charged.append((kind,count)),uuid.uuid4().hex)
        self.key=str(uuid.uuid4())

    @staticmethod
    def photo():
        out=io.BytesIO()
        Image.new("RGB",(10,10),"blue").save(out,"JPEG")
        return out.getvalue()

    def exercise(self,raw,mime):
        p1,p2=raw[:100],raw[100:]
        self.store.stage(self.key,1,p1)
        self.store.stage(self.key,2,p2)
        count=len(self.transport.calls)
        self.store.stage(self.key,2,p2)
        self.assertEqual(count,len(self.transport.calls))
        self.store.verify(self.key,2,hashlib.sha256(raw).digest(),mime)
        self.assertEqual(self.store.read(self.key,5,100),raw[5:105])
        self.assertTrue(all(data is None or raw not in data for data in self.transport.files.values()))
        self.store.clear_parts(self.key)
        self.assertEqual(len(self.transport.files),1)
        self.assertIsNone(self.vault.get(self.key,"1"))
        self.assertIsNotNone(self.vault.get(self.key,"verified"))
        self.store.remove(self.key)
        self.assertEqual(self.transport.files,{})
        self.assertEqual(self.vault.keys,{})
        with self.assertRaises(Problem):
            self.store.read(self.key,0,10)

    def test_jpeg_publishing_mock(self):
        self.exercise(self.photo(),"image/jpeg")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires media tools")
    def test_generated_mp4(self):
        raw=subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i","color=size=96x64:duration=1",
            "-c:v","libx264","-movflags","frag_keyframe+empty_moov","-f","mp4","pipe:1"])
        self.exercise(raw,"video/mp4")

    def test_crypto_ranges_cross_blocks_and_fail_authentication(self):
        raw=os.urandom(BLOCK+200)
        key=os.urandom(32)
        out=io.BytesIO()
        encrypt(self.key,"1",io.BytesIO(raw),out,len(raw),key)
        ciphertext=out.getvalue()
        self.assertEqual(len(ciphertext),ciphertext_size(len(raw)))
        fetch=lambda o,n:ciphertext[o:o+n]
        self.assertEqual(read_range(self.key,"1",len(raw),key,BLOCK-50,100,fetch),
                         raw[BLOCK-50:BLOCK+50])
        for resource,part,k in ((str(uuid.uuid4()),"1",key),(self.key,"2",key),(self.key,"1",os.urandom(32))):
            with self.assertRaises(Problem):
                read_range(resource,part,len(raw),k,0,5,fetch)
        with self.assertRaises(Problem):
            read_range(self.key,"1",len(raw),key,0,5,lambda o,n:bytes(n))

    def test_unknown_reserve_does_not_retry_or_release(self):
        self.transport.fail_reserve=True
        with self.assertRaises(Problem):
            self.store.stage(self.key,1,self.photo())
        with self.assertRaises(Problem):
            self.store.stage(self.key,1,self.photo())
        self.assertEqual(self.transport.calls,[("POST","/file/reserve")])
        with self.assertRaises(Problem):
            self.store.remove(self.key)
        self.assertEqual(self.vault.keys,{})
        self.assertEqual(self.journal.get(self.key,"1").state,"intent")

    def test_unknown_put_preserves_recoverable_ciphertext_receipt(self):
        self.transport.fail_put=True
        with self.assertRaises(Problem):
            self.store.stage(self.key,1,self.photo())
        with self.assertRaises(Problem):
            self.store.stage(self.key,1,self.photo())
        self.assertEqual(len(self.transport.staged),1)
        with self.assertRaises(Problem):
            self.store.remove(self.key)
        self.assertEqual(self.vault.keys,{})
        self.assertEqual(self.journal.get(self.key,"1").state,"put_pending")
        self.assertIsNotNone(self.journal.get(self.key,"1").owner_token)

    def test_unknown_confirm_can_delete_known_resource_not_republish(self):
        self.transport.fail_confirm=True
        with self.assertRaises(Problem):
            self.store.stage(self.key,1,self.photo())
        with self.assertRaises(Problem):
            self.store.stage(self.key,1,self.photo())
        self.store.remove(self.key)
        self.assertEqual(self.transport.files,{})
        self.assertEqual(self.vault.keys,{})
        self.assertIsNone(self.journal.get(self.key,"1").owner_token)

    def test_provider_recovery_is_not_purge_and_key_gone(self):
        self.store.stage(self.key,1,self.photo())
        row=self.journal.get(self.key,"1")
        self.transport.recoverable=True
        with self.assertRaises(Problem):
            self.store.remove(self.key)
        self.assertIn(row.file_id,self.transport.files)
        self.assertIsNone(self.vault.get(self.key,"1"))
        self.assertIsNotNone(self.journal.get(self.key,"1").owner_token)
        self.transport.recoverable=False
        self.store.remove(self.key)
        self.assertEqual(self.journal.get(self.key,"1").state,"purged")

    def test_bad_presigned_host_is_never_contacted(self):
        self.transport.bad_url=True
        with self.assertRaises(Problem):
            self.store.stage(self.key,1,self.photo())
        self.assertFalse(any(method=="PUT" for method,_ in self.transport.calls))

    def test_config_cannot_enable_incomplete_provider(self):
        with patch.dict(os.environ,{"MOBSTER_STORY_STORAGE_PROVIDER":"story_storage_to",
            "MOBSTER_STORY_STORAGE_TO_VERIFIED_ENABLED":"true"}):
            with self.assertRaises(Problem) as problem:
                open_store()
            self.assertEqual(problem.exception.code,"storage_to_contract_unverified")
