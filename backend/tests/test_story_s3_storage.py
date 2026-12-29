"""Provider contract tests; no account credentials or external writes."""
import hashlib
import io
import shutil
import subprocess
import unittest
import uuid

from PIL import Image
from backend.mobster.temporary_media_store import S3StoryStore
from backend.mobster.ephemeral_api import Problem


class FakeS3:
    def __init__(self):
        self.objects={}
        self.failed=False
        self.delete_error=False

    def put_object(self,*,Bucket,Key,Body,**kwargs):
        if self.failed:
            raise OSError()
        self.objects[Key]=Body if isinstance(Body,bytes) else Body.read()

    def get_object(self,*,Bucket,Key,Range=None):
        data=self.objects[Key]
        full=len(data)
        if Range:
            first,last=map(int,Range.removeprefix("bytes=").split("-"))
            data=data[first:last+1]
            return {"ContentLength":len(data),"ContentRange":f"bytes {first}-{last}/{full}","Body":io.BytesIO(data)}
        return {"ContentLength":len(data),"Body":io.BytesIO(data)}

    def list_objects_v2(self,*,Bucket,Prefix,MaxKeys):
        keys=sorted(k for k in self.objects if k.startswith(Prefix))
        return {"IsTruncated":len(keys)>MaxKeys,"Contents":[{"Key":k} for k in keys[:MaxKeys]]}

    def delete_objects(self,*,Bucket,Delete):
        if self.delete_error:
            return {"Errors":[{"Code":"AccessDenied"}]}
        for obj in Delete["Objects"]:
            self.objects.pop(obj["Key"],None)
        return {}


class S3StoryStoreTest(unittest.TestCase):
    def setUp(self):
        self.client=FakeS3()
        self.store=S3StoryStore(self.client,"test-private")
        self.key=str(uuid.uuid4())

    @staticmethod
    def image():
        buffer=io.BytesIO()
        Image.new("RGB",(16,16),"blue").save(buffer,"JPEG")
        return buffer.getvalue()

    def exercise(self,data,mime):
        self.store.stage(self.key,1,data[:100])
        self.store.stage(self.key,2,data[100:])
        digest=hashlib.sha256(data).digest()
        self.store.verify(self.key,2,digest,mime)
        # Verify retry overwrites the same immutable destination.
        self.store.verify(self.key,2,digest,mime)
        self.assertEqual(len(self.client.objects),3)
        self.assertEqual(self.store.read(self.key,50,100),data[50:150])
        self.store.clear_parts(self.key)
        self.assertEqual(len(self.client.objects),1)
        self.store.clear_parts(self.key)
        self.client.delete_error=True
        with self.assertRaises(Problem):
            self.store.remove(self.key)
        self.assertEqual(len(self.client.objects),1)
        self.client.delete_error=False
        self.store.remove(self.key)
        self.store.remove(self.key)
        self.assertFalse(self.client.objects)

    def test_jpeg_verify_retry_and_purge(self):
        self.exercise(self.image(),"image/jpeg")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires media validation tools")
    def test_video_validated_from_unlinked_scratch(self):
        media=subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i",
            "color=size=96x64:duration=1","-c:v","libx264","-movflags","frag_keyframe+empty_moov",
            "-f","mp4","pipe:1"])
        self.exercise(media,"video/mp4")

    def test_failure_never_marks_verified(self):
        data=self.image()
        self.store.stage(self.key,1,data)
        with self.assertRaises(Problem):
            self.store.verify(self.key,1,b"bad","image/jpeg")
        self.assertEqual(len(self.client.objects),1)
        self.client.failed=True
        with self.assertRaises(Problem):
            self.store.verify(self.key,1,hashlib.sha256(data).digest(),"image/jpeg")
        self.assertEqual(len(self.client.objects),1)
