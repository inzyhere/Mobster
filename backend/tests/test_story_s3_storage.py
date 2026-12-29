"""Provider contract tests; no account credentials or external writes."""
import hashlib
import io
import os
import tempfile
import shutil
import subprocess
import unittest
import uuid
from unittest.mock import patch

from PIL import Image
from backend.mobster.temporary_media_store import FileStore, S3StoryStore, selected_provider, open_store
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


class StoryStorageSelectionTest(unittest.TestCase):
    def test_unsupported_storage_provider_fails_closed(self):
        with patch.dict(os.environ, {"MOBSTER_STORY_STORAGE_PROVIDER": "unsupported_legacy_provider"}):
            with self.assertRaises(Problem) as rejected:
                selected_provider()
            self.assertEqual(rejected.exception.code, "unsafe_storage")
            with self.assertRaises(Problem) as rejected:
                open_store()
            self.assertEqual(rejected.exception.code, "unsafe_storage")
            with self.assertRaises(Problem) as rejected:
                open_store("unsupported_legacy_provider")
            self.assertEqual(rejected.exception.code, "unsupported_story_storage")

    def test_supported_story_storage_providers_preserved(self):
        for provider in ("private_fs", "story_s3", "story_b2"):
            with patch.dict(os.environ, {"MOBSTER_STORY_STORAGE_PROVIDER": provider}):
                self.assertEqual(selected_provider(), provider)
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"MOBSTER_STORY_ROOT": root}):
            self.assertIsInstance(open_store("private_fs"), FileStore)
        with patch("backend.mobster.temporary_media_store.S3StoryStore") as s3:
            s3.provider = "story_s3"
            self.assertIs(open_store("story_s3"), s3.return_value)
        with patch("backend.mobster.story_b2_storage.B2StoryStore") as b2:
            self.assertIs(open_store("story_b2"), b2.return_value)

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
