"""Private filesystem adapter. One operator-owned nonpublic root, no provider URLs."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.parse import urlsplit
from typing import Protocol
from .ephemeral_api import check, Problem, uid

MIB=1024**2
PART=2*MIB


class TemporaryStore(Protocol):
    def stage(self, key, number, data): ...
    def verify(self, key, parts, digest, mime): ...
    def read(self, key, offset, length): ...
    def remove(self, key): ...


def sync_directory(path):
    """Durable renames so a committed receipt cannot outlive its file."""
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def video(path,pass_fds=()):
    def run(program, options):
        return subprocess.run([program, "-nostdin", "-v", "error", "-protocol_whitelist", "file",
            "-f", "mov", "-i", str(path), *options], stdin=subprocess.DEVNULL, timeout=45,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,pass_fds=pass_fds) if program=="ffmpeg" else subprocess.run(
            [program,"-v","error","-protocol_whitelist","file","-f","mov","-i",str(path),*options],
            stdin=subprocess.DEVNULL,timeout=10,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True,pass_fds=pass_fds)
    with path.open("rb") as stream:
        check(stream.read(12)[4:8]==b"ftyp",415)
    meta=json.loads(run("ffprobe",["-show_entries","stream=codec_type,codec_name,width,height:format=duration",
                               "-of","json"]).stdout)
    streams=meta["streams"]
    duration=round(float(meta["format"]["duration"])*1000)
    check(1<=duration<=60000 and 1<=len(streams)<=2 and
          sum(t["codec_type"]=="video" for t in streams)==1,415)
    for t in streams:
        check((t["codec_name"]=="h264" and 0<t["width"]*t["height"]<=2073600)
              or t["codec_name"]=="aac",415)
    run("ffmpeg",["-xerror","-map","0","-f","null","-"])
    return duration


def validate_media(path,mime,pass_fds=()):
    if mime=="video/mp4":
        return video(path,pass_fds=pass_fds)
    from PIL import Image
    with Image.open(path) as im:
        check(Image.MIME[im.format]==mime and not getattr(im,"is_animated",False)
            and im.width*im.height<=24000000 and not im.getexif().get_ifd(34853),415)
        im.load()
    return 5000


class FileStore:
    provider="private_fs"
    def __init__(self):
        root=Path(os.getenv("MOBSTER_STORY_ROOT",""))
        check(root.is_absolute() and root.is_dir() and not root.is_symlink()
              and root.stat().st_uid==os.getuid() and not root.stat().st_mode & 0o077,503,"unsafe_storage")
        self.root=root

    def folder(self,key):
        return self.root/uid(key)

    def stage(self,key,number,data):
        # The upload row lock serializes all writers for this key. Keep a
        # deterministic scratch name so interrupted writes cannot accumulate.
        check(type(number) is int and number>0 and 0<len(data)<=PART)
        folder=self.folder(key)
        folder.mkdir(exist_ok=True,mode=0o700)
        sync_directory(self.root)
        check(folder.is_dir() and not folder.is_symlink() and
              folder.stat().st_uid==os.getuid() and not folder.stat().st_mode & 0o077,503,"unsafe_storage")
        scratch=folder/"part.pending"
        try:
            with scratch.open("wb") as tmp:
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(scratch,folder/str(number))
            sync_directory(folder)
        finally:
            scratch.unlink(missing_ok=True)

    def verify(self,key,parts,digest,mime):
        folder=self.folder(key)
        path=folder/"checking"
        actual=hashlib.sha256()
        try:
            # Only an unverified row reaches this path. A previous verified
            # file left by a failed DB commit can be regenerated from parts,
            # but must not coexist with another assembly scratch file.
            (folder/"verified").unlink(missing_ok=True)
            with path.open("wb") as out:
                for n in range(1,parts+1):
                    data=(folder/str(n)).read_bytes()
                    actual.update(data)
                    out.write(data)
                out.flush()
                os.fsync(out.fileno())
            check(actual.digest()==digest,422,"digest_mismatch")
            duration=validate_media(path,mime)
            os.replace(path,folder/"verified")
            sync_directory(folder)
            return duration
        except (ValueError,KeyError,OSError,subprocess.SubprocessError,OverflowError,RuntimeError) as exc:
            raise Problem(415,"invalid_media") from exc
        finally:
            path.unlink(missing_ok=True)

    def clear_parts(self,key):
        folder=self.folder(key)
        # Never remove retryable parts until a verified object exists and the
        # database marked completion in a committed transaction.
        check((folder/"verified").is_file(),503,"verified_media_missing")
        for part in folder.iterdir():
            if part.name!="verified":
                part.unlink(missing_ok=True)
        sync_directory(folder)

    def read(self,key,offset,length):
        with (self.folder(key)/"verified").open("rb") as stream:
            stream.seek(offset)
            return stream.read(length)

    def remove(self,key):
        path=self.folder(key)
        if path.exists():
            shutil.rmtree(path)
        sync_directory(self.root)
        check(not path.exists(),503)

class S3StoryStore:
    """Dedicated, private, unversioned S3 bucket; no public/presigned URLs.

    Configuration must be verified independently before story admission:
    bucket access/versions/lifecycle, provider quotas and cleanup schedules.
    Existing upload row locks serialize all writers per upload ID.
    """
    provider="story_s3"
    max_parts=16

    def __init__(self, client=None, bucket=None):
        if client is not None:
            self.client,self.bucket=client,bucket
            return
        endpoint=os.getenv("MOBSTER_STORY_S3_ENDPOINT","")
        parsed=urlsplit(endpoint)
        region=os.getenv("MOBSTER_STORY_S3_REGION","")
        access=os.getenv("MOBSTER_STORY_S3_ACCESS_KEY_ID","")
        secret=os.getenv("MOBSTER_STORY_S3_SECRET_ACCESS_KEY","")
        self.bucket=os.getenv("MOBSTER_STORY_S3_BUCKET","")
        check(parsed.scheme=="https" and parsed.hostname and not parsed.username
              and not parsed.password and not parsed.query and not parsed.fragment
              and all((region,access,secret,self.bucket)),503,"unsafe_storage")
        from .neon_object_storage import NeonObjectStorage
        self.client=NeonObjectStorage(endpoint=endpoint,region=region,access_key_id=access,
                                       secret_access_key=secret,bucket=self.bucket).client

    def prefix(self,key):
        return "mobster-stories-v1/"+uid(key)+"/"

    def path(self,key,part):
        return self.prefix(key)+str(part)

    def _provider_call(self,method,**kwargs):
        try:
            return getattr(self.client,method)(Bucket=self.bucket,**kwargs)
        except Exception as exc:
            # Provider/network failure remains retryable, never success.
            raise Problem(503,"story_storage_unavailable") from exc

    def stage(self,key,number,data):
        check(type(number) is int and 1<=number<=self.max_parts and 0<len(data)<=PART)
        self._provider_call("put_object",Key=self.path(key,number),Body=data,
                            ContentType="application/octet-stream",CacheControl="no-store")

    def _bytes(self,path,maximum,**kwargs):
        response=self._provider_call("get_object",Key=path,**kwargs)
        stream=response["Body"]
        try:
            count=response["ContentLength"]
            check(type(count) is int and 0<count<=maximum,503,"story_storage_malformed")
            if "Range" in kwargs:
                expected=kwargs["Range"].removeprefix("bytes=")
                content_range=response.get("ContentRange","")
                check(content_range.startswith("bytes "+expected+"/")
                      and content_range.split("/")[-1].isascii()
                      and content_range.split("/")[-1].isdecimal(),503,"story_storage_malformed")
            data=stream.read(count+1)
            check(len(data)==count,503,"story_storage_malformed")
            return data
        except (KeyError,OSError) as exc:
            raise Problem(503,"story_storage_unavailable") from exc
        finally:
            stream.close()

    def verify(self,key,parts,digest,mime):
        check(type(parts) is int and 1<=parts<=self.max_parts)
        assembled=self.path(key,"verified")
        # An unnamed local scratch inode is reclaimed even on process death.
        # Linux fd paths let the decoder inspect it without a named file.
        with tempfile.TemporaryFile(prefix="mobster-story-") as body:
            path=Path("/proc/self/fd")/str(body.fileno())
            check(path.exists(),503,"unsafe_storage")
            actual=hashlib.sha256()
            for number in range(1,parts+1):
                data=self._bytes(self.path(key,number),PART)
                actual.update(data)
                body.write(data)
            check(actual.digest()==digest,422,"digest_mismatch")
            body.flush()
            size=body.tell()
            body.seek(0)
            try:
                duration=validate_media(path,mime,pass_fds=(body.fileno(),))
            except (ValueError,KeyError,OSError,subprocess.SubprocessError,OverflowError,RuntimeError) as exc:
                raise Problem(415,"invalid_media") from exc
            body.seek(0)
            self._provider_call("put_object",Key=assembled,Body=body,ContentLength=size,
                ContentType=mime,CacheControl="private, no-store")
            return duration

    def _keys(self,key):
        result=self._provider_call("list_objects_v2",Prefix=self.prefix(key),
                                   MaxKeys=self.max_parts+2)
        check(not result.get("IsTruncated"),503,"story_cleanup_incomplete")
        keys=[item["Key"] for item in result.get("Contents",[])]
        check(all(item.startswith(self.prefix(key)) for item in keys),503,"story_cleanup_incomplete")
        return keys

    def _delete(self,keys):
        if keys:
            result=self._provider_call("delete_objects",Delete={"Objects":[{"Key":key} for key in keys]})
            check(not result.get("Errors"),503,"story_cleanup_incomplete")

    def clear_parts(self,key):
        verified=self.path(key,"verified")
        keys=self._keys(key)
        check(verified in keys,503,"verified_media_missing")
        self._delete([key for key in keys if key!=verified])
        check(self._keys(key)==[verified],503,"story_cleanup_incomplete")

    def read(self,key,offset,length):
        check(type(offset) is int and offset>=0 and type(length) is int and 0<length<=512*1024)
        data=self._bytes(self.path(key,"verified"),length,Range=f"bytes={offset}-{offset+length-1}")
        check(len(data)==length,503,"story_storage_malformed")
        return data

    def remove(self,key):
        self._delete(self._keys(key))
        check(not self._keys(key),503,"story_cleanup_incomplete")


def selected_provider():
    name=os.getenv("MOBSTER_STORY_STORAGE_PROVIDER","private_fs")
    check(name in (FileStore.provider,S3StoryStore.provider,"story_b2","story_storage_to"),503,"unsafe_storage")
    return name


def open_store(provider=None,*,budget_factory=None):
    provider=selected_provider() if provider is None else provider
    if provider==FileStore.provider:
        return FileStore()
    if provider==S3StoryStore.provider:
        return S3StoryStore()
    if provider=="story_b2":
        from .story_b2_storage import B2StoryStore
        return B2StoryStore(budget_factory=budget_factory)
    if provider=="story_storage_to":
        from .story_storage_to_preview import production_store
        return production_store()
    raise Problem(503,"unsupported_story_storage")
