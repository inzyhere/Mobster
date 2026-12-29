"""Private filesystem adapter. One operator-owned nonpublic root, no provider URLs."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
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


def video(path):
    def run(program, options):
        return subprocess.run([program, "-nostdin", "-v", "error", "-protocol_whitelist", "file",
            "-f", "mov", "-i", str(path), *options], stdin=subprocess.DEVNULL, timeout=45,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True) if program=="ffmpeg" else subprocess.run(
            [program,"-v","error","-protocol_whitelist","file","-f","mov","-i",str(path),*options],
            stdin=subprocess.DEVNULL,timeout=10,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True)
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
            if mime=="video/mp4":
                duration=video(path)
            else:
                from PIL import Image
                with Image.open(path) as im:
                    check(Image.MIME[im.format]==mime and not getattr(im,"is_animated",False)
                        and im.width*im.height<=24000000 and not im.getexif().get_ifd(34853),415)
                    im.load()
                duration=5000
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
