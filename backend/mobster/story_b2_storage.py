"""Version-aware B2 private Story storage. Never returns provider URLs."""
import hashlib
import os
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from .ephemeral_api import Problem,check
from .temporary_media_store import S3StoryStore,PART,validate_media
from .story_b2_budget import MAX_WRITE_ATTEMPTS,reserve


class B2StoryStore(S3StoryStore):
    provider="story_b2"
    max_versions=3*(S3StoryStore.max_parts+1)+16

    def __init__(self,client=None,bucket=None,budget_factory=None,budget=None):
        self.budget=budget or (lambda *args,**kwargs: reserve(budget_factory,*args,**kwargs))
        if client is not None:
            self.client,self.bucket=client,bucket
            return
        endpoint=os.getenv("MOBSTER_STORY_B2_ENDPOINT","")
        region=os.getenv("MOBSTER_STORY_B2_REGION","")
        parsed=urlsplit(endpoint)
        access=os.getenv("MOBSTER_STORY_B2_ACCESS_KEY_ID","")
        secret=os.getenv("MOBSTER_STORY_B2_SECRET_ACCESS_KEY","")
        self.bucket=os.getenv("MOBSTER_STORY_B2_BUCKET","")
        check(parsed.scheme=="https" and re.fullmatch(r"s3\.[a-z0-9-]+\.backblazeb2\.com",parsed.hostname or "")
              and parsed.hostname=="s3."+region+".backblazeb2.com"
              and parsed.port in (None,443) and not parsed.username and not parsed.password
              and parsed.path in ("","/") and not parsed.query and not parsed.fragment
              and all((region,access,secret,self.bucket)),503,"unsafe_storage")
        import boto3
        from botocore.config import Config
        self.client=boto3.client("s3",endpoint_url=endpoint,region_name=region,
                    aws_access_key_id=access,aws_secret_access_key=secret,
                    config=Config(signature_version="s3v4",s3={"addressing_style":"path"},
                    connect_timeout=5,read_timeout=30,retries={"total_max_attempts":1}))

    @staticmethod
    def version(value):
        check(isinstance(value,str) and value!="null" and 1<=len(value)<=1024
              and all(33<=ord(ch)<=126 for ch in value),503,"story_version_missing")
        return value

    def _put(self,key,part,body,**kwargs):
        self.budget("put",write=(key,str(part)))
        response=self._provider_call("put_object",Key=self.path(key,part),Body=body,**kwargs)
        return self.version(response.get("VersionId"))

    def _version_bytes(self,key,part,version,maximum,range_header=None):
        version=self.version(version)
        self.budget("get")
        self.budget("read_bytes",maximum)
        params={"VersionId":version}
        if range_header:
            params["Range"]=range_header
        response=self._provider_call("get_object",Key=self.path(key,part),**params)
        stream=response["Body"]
        try:
            check(self.version(response.get("VersionId"))==version,503,"story_version_changed")
            count=response.get("ContentLength")
            check(type(count) is int and 0<count<=maximum,503,"story_storage_malformed")
            if range_header:
                expected=range_header.removeprefix("bytes=")
                value=response.get("ContentRange","")
                check(value.startswith("bytes "+expected+"/") and value.split("/")[-1].isascii()
                       and value.split("/")[-1].isdecimal(),503,"story_storage_malformed")
            data=stream.read(count+1)
            check(len(data)==count,503,"story_storage_malformed")
            return data
        finally:
            stream.close()

    def stage(self,key,number,data):
        check(type(number) is int and 1<=number<=self.max_parts and 0<len(data)<=PART)
        return self._put(key,number,data,ContentType="application/octet-stream",
                         CacheControl="private, no-store",ContentLength=len(data))

    def verify(self,key,parts,digest,mime):
        check(type(parts) is dict and 1<=len(parts)<=self.max_parts
              and set(parts)==set(range(1,len(parts)+1)),503,"story_version_missing")
        with tempfile.TemporaryFile(prefix="mobster-story-b2-") as body:
            path=Path("/proc/self/fd")/str(body.fileno())
            check(path.exists(),503,"unsafe_storage")
            actual=hashlib.sha256()
            for number,(version,size) in sorted(parts.items()):
                check(type(size) is int and 0<size<=PART,503,"story_storage_malformed")
                data=self._version_bytes(key,number,version,size)
                check(len(data)==size,503,"story_storage_malformed")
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
            version=self._put(key,"verified",body,ContentLength=size,ContentType=mime,
                              CacheControl="private, no-store")
            return duration,version

    def read(self,key,offset,length,version):
        check(type(offset) is int and offset>=0 and type(length) is int and 0<length<=512*1024)
        data=self._version_bytes(key,"verified",version,length,
                                 f"bytes={offset}-{offset+length-1}")
        check(len(data)==length,503,"story_storage_malformed")
        return data

    def _versions(self,key):
        prefix=self.prefix(key)
        result=[]
        cursor={}
        seen=set()
        # Bound loops even if a provider returns malformed pagination.
        for _ in range(self.max_versions+1):
            self.budget("cleanup_list")
            page=self._provider_call("list_object_versions",Prefix=prefix,MaxKeys=100,**cursor)
            for group in ("Versions","DeleteMarkers"):
                for item in page.get(group,[]):
                    name=item.get("Key")
                    version=self.version(item.get("VersionId"))
                    check(isinstance(name,str) and name.startswith(prefix),503,"story_cleanup_incomplete")
                    entry=(name,version,group=="DeleteMarkers")
                    check(entry not in result,503,"story_cleanup_incomplete")
                    result.append(entry)
                    check(len(result)<=self.max_versions,503,"story_cleanup_incomplete")
            if not page.get("IsTruncated"):
                return result
            marker=(page.get("NextKeyMarker"),page.get("NextVersionIdMarker"))
            check(isinstance(marker[0],str) and marker[0].startswith(prefix) and
                  isinstance(marker[1],str) and marker not in seen,503,"story_cleanup_incomplete")
            seen.add(marker)
            cursor={"KeyMarker":marker[0],"VersionIdMarker":marker[1]}
        raise Problem(503,"story_cleanup_incomplete")

    def _permanent_delete(self,entries):
        if not entries:
            return
        self.budget("cleanup_delete",len(entries))
        response=self._provider_call("delete_objects",Delete={"Objects":[
            {"Key":key,"VersionId":version} for key,version,_ in entries]})
        check(not response.get("Errors"),503,"story_cleanup_incomplete")

    def clear_parts(self,key,version):
        expected=(self.path(key,"verified"),self.version(version),False)
        entries=self._versions(key)
        check(expected in entries,503,"verified_media_missing")
        self._permanent_delete([entry for entry in entries if entry!=expected])
        check(self._versions(key)==[expected],503,"story_cleanup_incomplete")

    def remove(self,key):
        entries=self._versions(key)
        self._permanent_delete(entries)
        check(not self._versions(key),503,"story_cleanup_incomplete")
        return len(entries)
