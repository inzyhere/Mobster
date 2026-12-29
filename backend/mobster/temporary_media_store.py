"""Private filesystem adapter. One operator-owned nonpublic root, no provider URLs."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Protocol
from .ephemeral_api import check, Problem, uid

MIB=1024**2
PART=2*MIB


class TemporaryStore(Protocol):
    def stage(self, key, number, data): ...
    def verify(self, key, parts, digest, mime): ...
    def read(self, key, offset, length): ...
    def remove(self, key): ...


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
        folder=self.folder(key)
        folder.mkdir(exist_ok=True,mode=0o700)
        with tempfile.NamedTemporaryFile(dir=folder,delete=False) as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name,folder/str(number))

    def verify(self,key,parts,digest,mime):
        folder=self.folder(key)
        path=folder/"checking"
        actual=hashlib.sha256()
        with path.open("wb") as out:
            for n in range(1,parts+1):
                data=(folder/str(n)).read_bytes()
                actual.update(data)
                out.write(data)
        check(actual.digest()==digest,422,"digest_mismatch")
        try:
            if mime=="video/mp4":
                duration=video(path)
            else:
                from PIL import Image
                with Image.open(path) as im:
                    check(Image.MIME[im.format]==mime and not getattr(im,"is_animated",False)
                        and im.width*im.height<=24000000 and not im.getexif().get_ifd(34853),415)
                    im.load()
                duration=5000
        except (ValueError,KeyError,OSError,subprocess.SubprocessError,OverflowError,RuntimeError) as exc:
            raise Problem(415,"invalid_media") from exc
        os.replace(path,folder/"verified")
        return duration

    def clear_parts(self,key):
        for part in self.folder(key).iterdir():
            if part.name!="verified":
                part.unlink(missing_ok=True)

    def read(self,key,offset,length):
        with (self.folder(key)/"verified").open("rb") as stream:
            stream.seek(offset)
            return stream.read(length)

    def remove(self,key):
        path=self.folder(key)
        if path.exists():
            shutil.rmtree(path)
        check(not path.exists(),503)
