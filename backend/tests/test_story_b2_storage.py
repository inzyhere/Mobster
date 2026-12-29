"""Synthetic-media/version-aware B2 regression tests, no credentials or network."""
import hashlib
import io
import os
import shutil
import subprocess
import unittest
import uuid
from unittest.mock import MagicMock,patch
from PIL import Image
from backend.mobster.story_b2_storage import B2StoryStore
from backend.mobster.story_b2_budget import reserve
from backend.mobster.ephemeral_api import Problem


class FakeB2:
    def __init__(self):
        self.objects={}
        self.writes=0
        self.fail_upload_response=False
        self.fail_delete=False
        self.wrong_version=False

    def put_object(self,*,Bucket,Key,Body,**kwargs):
        version=str(self.writes+1)
        self.writes+=1
        self.objects[(Key,version)]=Body if isinstance(Body,bytes) else Body.read()
        if self.fail_upload_response:
            raise OSError("lost response after remote success")
        return {"VersionId":version}

    def get_object(self,*,Bucket,Key,VersionId,Range=None):
        raw=self.objects[(Key,VersionId)]
        response={"VersionId":VersionId if not self.wrong_version else "wrong"}
        if Range:
            first,last=map(int,Range.removeprefix("bytes=").split("-"))
            response["ContentRange"]=f"bytes {first}-{last}/{len(raw)}"
            raw=raw[first:last+1]
        return dict(response,ContentLength=len(raw),Body=io.BytesIO(raw))

    def list_object_versions(self,*,Bucket,Prefix,MaxKeys,KeyMarker=None,VersionIdMarker=None):
        keys=sorted(k for k in self.objects if k[0].startswith(Prefix))
        if KeyMarker:
            keys=[k for k in keys if k>(KeyMarker,VersionIdMarker)]
        # Exercise pagination with tiny pages, including delete markers.
        page=keys[:2]
        return dict(Versions=[{"Key":key,"VersionId":version} for key,version in page
                              if self.objects[key,version] is not None],
                    DeleteMarkers=[{"Key":key,"VersionId":version} for key,version in page
                                   if self.objects[key,version] is None],
                    IsTruncated=len(keys)>len(page),
                    NextKeyMarker=page[-1][0] if page else None,
                    NextVersionIdMarker=page[-1][1] if page else None)

    def delete_objects(self,*,Bucket,Delete):
        for obj in Delete["Objects"]:
            # A missing VersionId would leave a delete marker; reject it.
            assert obj["VersionId"]
            if self.fail_delete:
                return {"Errors":[{"Code":"Denied"}]}
            self.objects.pop((obj["Key"],obj["VersionId"]),None)
        return {}


class Budget:
    def __init__(self):
        self.charges=[]
        self.attempts={}
    def __call__(self,resource,count=1,write=None):
        self.charges.append((resource,count))
        if write:
            self.attempts[write]=self.attempts.get(write,0)+1
            if self.attempts[write]>3:
                raise Problem(429,"story_provider_write_attempts")


class StoryB2Test(unittest.TestCase):
    def setUp(self):
        self.client=FakeB2()
        self.budget=Budget()
        self.store=B2StoryStore(self.client,"private",budget=self.budget)
        self.key=str(uuid.uuid4())

    @staticmethod
    def image():
        raw=io.BytesIO()
        Image.new("RGB",(10,10),"blue").save(raw,"JPEG")
        return raw.getvalue()

    def exercise(self,raw,mime):
        p1,p2=raw[:100],raw[100:]
        self.client.fail_upload_response=True
        with self.assertRaises(Problem):
            self.store.stage(self.key,1,p1)
        self.client.fail_upload_response=False
        a=self.store.stage(self.key,1,p1)
        b=self.store.stage(self.key,2,p2)
        parts={1:(a,len(p1)),2:(b,len(p2))}
        duration,version=self.store.verify(self.key,parts,hashlib.sha256(raw).digest(),mime)
        self.assertGreater(duration,0)
        # A newer version of the same name is NOT what the viewer receives.
        self.client.put_object(Bucket="private",Key=self.store.path(self.key,"verified"),Body=b"wrong")
        self.client.objects[(self.store.path(self.key,"verified"),"marker")]=None
        self.assertEqual(self.store.read(self.key,1,50,version),raw[1:51])
        self.client.wrong_version=True
        with self.assertRaises(Problem):
            self.store.read(self.key,1,50,version)
        self.client.wrong_version=False
        self.client.fail_delete=True
        with self.assertRaises(Problem):
            self.store.clear_parts(self.key,version)
        self.client.fail_delete=False
        self.store.clear_parts(self.key,version)
        self.assertEqual(list(self.client.objects),[(self.store.path(self.key,"verified"),version)])
        # A late commit of an uncertain upload must also disappear.
        self.client.put_object(Bucket="private",Key=self.store.path(self.key,1),Body=p1)
        self.assertEqual(self.store.remove(self.key),2)
        self.assertEqual(self.store.remove(self.key),0)
        self.assertFalse(self.client.objects)
        self.assertIn(("put",1),self.budget.charges)
        self.assertIn(("cleanup_list",1),self.budget.charges)
        self.assertIn(("read_bytes",50),self.budget.charges)

    def test_jpeg_version_pinned_read_and_permanent_purge(self):
        self.exercise(self.image(),"image/jpeg")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires media tools")
    def test_generated_mp4_version_pinned(self):
        raw=subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i","color=size=96x64:duration=1",
             "-c:v","libx264","-movflags","frag_keyframe+empty_moov","-f","mp4","pipe:1"])
        self.exercise(raw,"video/mp4")

    def test_no_more_than_three_unknown_remote_writes(self):
        self.client.fail_upload_response=True
        for _ in range(3):
            with self.assertRaises(Problem):
                self.store.stage(self.key,1,b"test")
        with self.assertRaises(Problem) as exc:
            self.store.stage(self.key,1,b"test")
        self.assertEqual(exc.exception.status,429)
        self.assertEqual(self.client.writes,3)
        self.assertEqual(self.store.remove(self.key),3)
        self.assertEqual(self.client.objects,{})

    def test_budget_commits_before_ambiguous_remote_write(self):
        factory=MagicMock()
        db=factory.return_value.__enter__.return_value
        cur=db.cursor.return_value.__enter__.return_value
        cur.rowcount=1
        with patch.dict(os.environ,{"MOBSTER_STORY_B2_PUT_DAILY":"3"}):
            reserve(factory,"put",write=(self.key,"1"))
            self.assertEqual(cur.execute.call_count,2)
            factory.return_value.__exit__.assert_called_once_with(None,None,None)
            cur.rowcount=0
            with self.assertRaises(Problem) as exc:
                reserve(factory,"put",write=(self.key,"1"))
            self.assertEqual(exc.exception.status,429)
