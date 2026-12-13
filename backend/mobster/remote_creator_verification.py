"""Authenticated remote verification protocol. No provider credentials on worker.

Use only behind TLS on a trusted, dedicated scanner host. Request/response
authentication binds the job, body, nonce and expiry. Single-process worker
with bounded replay cache and concurrency; no automatic retries.
"""
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from urllib.parse import urlsplit, parse_qs

import requests

from .creator_cloud_onboarding import CloudConsentError
from .creator_version_verification import verify_source, CreatorMediaRejected
from .upload_policy import processing_limit
from .worker_readiness import tools_ready

MAX_BODY = 32768
WINDOW = 60
HEX = re.compile(r"[0-9a-f]{64}")
NONCE = re.compile(r"[0-9a-f]{32}")
HOST = re.compile(r"s3\.[a-z0-9-]+\.backblazeb2\.com")


class RemoteVerificationUnavailable(RuntimeError):
    pass


def encode(payload):
    return json.dumps(payload, sort_keys=True, separators=(",",":"), ensure_ascii=True).encode()


def sign(key, domain, nonce, timestamp, body):
    if not isinstance(key, bytes) or len(key) != 32:
        raise ValueError("remote verifier key must be 32 bytes")
    return hmac.new(key, domain.encode()+b"\n"+nonce.encode()+b"\n"+
                    str(timestamp).encode()+b"\n"+body, hashlib.sha256).hexdigest()


def valid_signature(key, domain, nonce, timestamp, body, signature):
    return (isinstance(nonce,str) and NONCE.fullmatch(nonce) is not None
            and type(timestamp) is int and isinstance(signature,str)
            and HEX.fullmatch(signature) is not None
            and hmac.compare_digest(sign(key,domain,nonce,timestamp,body),signature))


def validate_job(job):
    from .immediate_publication import MEDIA
    if not isinstance(job,dict) or set(job)!={"url","versionId","sha256","sizeBytes","mimeType"}:
        raise ValueError("invalid job")
    version, digest, size, mime = (job["versionId"],job["sha256"],job["sizeBytes"],job["mimeType"])
    if (not isinstance(version,str) or not 1<=len(version)<=1024 or version=="null"
            or any(ord(c)<33 or ord(c)>126 for c in version)
            or not isinstance(digest,str) or HEX.fullmatch(digest) is None
            or type(size) is not int or not 1<=size<=processing_limit()
            or not isinstance(mime,str) or mime not in MEDIA):
        raise ValueError("invalid job metadata")
    url = job["url"]
    if not isinstance(url,str) or not 1<=len(url)<=8192 or any(ord(c)<33 or ord(c)>126 for c in url):
        raise ValueError("invalid source URL")
    parsed = urlsplit(url)
    if (parsed.scheme!="https" or not HOST.fullmatch(parsed.hostname or "")
            or parsed.username is not None or parsed.password is not None
            or parsed.port not in (None,443) or parsed.fragment
            or not parsed.path.startswith("/")):
        raise ValueError("untrusted source endpoint")
    query = parse_qs(parsed.query,keep_blank_values=True,max_num_fields=32)
    if (query.get("versionId") != [version] or query.get("X-Amz-Algorithm") != ["AWS4-HMAC-SHA256"]
            or len(query.get("X-Amz-Signature",[]))!=1
            or HEX.fullmatch(query["X-Amz-Signature"][0]) is None):
        raise ValueError("source is not version pinned")
    return job


def read_bounded(response, limit):
    data=bytearray()
    for part in response.iter_content(chunk_size=8192):
        data.extend(part)
        if len(data)>limit:
            raise RemoteVerificationUnavailable("remote response too large")
    return bytes(data)


class GrantedSource:
    def __init__(self, job, http_get=requests.get):
        self.job,self.http_get=validate_job(job),http_get

    def download_to_file(self, key, destination):
        if key!="remote-media":
            raise CloudConsentError("source mismatch")
        job=self.job
        start=time.monotonic()
        with self.http_get(job["url"],stream=True,allow_redirects=False,
                           timeout=(5,15),headers={"Accept-Encoding":"identity"}) as response:
            if (response.status_code!=200 or response.headers.get("x-amz-version-id")!=job["versionId"]
                    or response.headers.get("Content-Length")!=str(job["sizeBytes"])
                    or response.headers.get("Content-Encoding","identity")!="identity"):
                raise RemoteVerificationUnavailable("source version or length unavailable")
            digest=hashlib.sha256()
            total=0
            with open(destination,"wb") as output:
                for part in response.iter_content(chunk_size=1024**2):
                    total+=len(part)
                    if total>job["sizeBytes"] or time.monotonic()-start>90:
                        raise RemoteVerificationUnavailable("source transfer limit exceeded")
                    digest.update(part)
                    output.write(part)
            if total!=job["sizeBytes"] or digest.hexdigest()!=job["sha256"]:
                raise RemoteVerificationUnavailable("source integrity mismatch")
            return {"sha256":job["sha256"],"sizeBytes":total}


class RemoteVerifierApp:
    """Mount one process behind TLS. Replay cache is local to this process."""
    def __init__(self,key,scanner,extractor,*,http_get=requests.get,clock=time.time):
        sign(key,"request","0"*32,0,b"")
        self.key,self.scanner,self.extractor=key,scanner,extractor
        self.http_get,self.clock=http_get,clock
        self.lock=threading.Lock()
        self.nonces={}

    def __call__(self,environ,start_response):
        def reply(status,payload,nonce=None):
            body=encode(payload)
            headers=[("Content-Type","application/json"),("Content-Length",str(len(body))),
                     ("Cache-Control","no-store")]
            if nonce is not None:
                stamp=int(self.clock())
                headers += [("X-Mobster-Timestamp",str(stamp)),
                            ("X-Mobster-Signature",sign(self.key,"response",nonce,stamp,body))]
            start_response(status,headers)
            return [body]
        if (environ.get("REQUEST_METHOD")!="POST" or environ.get("PATH_INFO")!="/verify"
                or environ.get("QUERY_STRING")):
            return reply("404 Not Found",{"error":"not_found"})
        try:
            size=int(environ.get("CONTENT_LENGTH","0"))
            nonce=environ.get("HTTP_X_MOBSTER_NONCE","")
            stamp=int(environ.get("HTTP_X_MOBSTER_TIMESTAMP","0"))
            if not 1<=size<=MAX_BODY or abs(self.clock()-stamp)>WINDOW:
                raise ValueError()
            body=environ["wsgi.input"].read(size)
            if len(body)!=size or not valid_signature(self.key,"request",nonce,stamp,body,
                    environ.get("HTTP_X_MOBSTER_SIGNATURE","")):
                raise ValueError()
        except (ValueError,TypeError,KeyError):
            return reply("401 Unauthorized",{"error":"unauthorized"})
        if not self.lock.acquire(blocking=False):
            return reply("503 Service Unavailable",{"error":"busy"},nonce)
        try:
            now=self.clock()
            self.nonces={k:v for k,v in self.nonces.items() if v>=now}
            if nonce in self.nonces or len(self.nonces)>=4096:
                return reply("409 Conflict",{"error":"replay_or_capacity"},nonce)
            self.nonces[nonce]=stamp+WINDOW
            job=json.loads(body)
            if job=={"operation":"ready"}:
                ready=tools_ready(self.scanner,self.extractor) and processing_limit()>0
                return reply("200 OK",{"ready":ready,"maxBytes":processing_limit() if ready else 0},nonce)
            job=validate_job(job)
            try:
                result=verify_source(GrantedSource(job,self.http_get),"remote-media",job["sizeBytes"],
                    job["versionId"],job["sha256"],job["mimeType"],self.scanner,self.extractor)
            except CreatorMediaRejected:
                return reply("200 OK",{"state":"rejected","sha256":job["sha256"],
                    "versionId":job["versionId"]},nonce)
            return reply("200 OK",result,nonce)
        except Exception:
            # Never echo URLs, secret-bearing request data, paths or scan logs.
            return reply("503 Service Unavailable",{"error":"verification_unavailable"},nonce)
        finally:
            self.lock.release()


class RemoteVerifierClient:
    def __init__(self,endpoint,key,*,http_post=requests.post,clock=time.time):
        parsed=urlsplit(endpoint)
        if (parsed.scheme!="https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.fragment or parsed.query
                or parsed.path!="/verify" or parsed.port not in (None,443)):
            raise ValueError("trusted HTTPS verifier endpoint required")
        sign(key,"request","0"*32,0,b"")
        self.endpoint,self.key,self.http_post,self.clock=endpoint,key,http_post,clock

    def _call(self,payload,timeout):
        nonce=secrets.token_hex(16)
        stamp=int(self.clock())
        body=encode(payload)
        if len(body)>MAX_BODY:
            raise RemoteVerificationUnavailable("job too large")
        try:
            with self.http_post(self.endpoint,data=body,headers={"Content-Type":"application/json",
                    "X-Mobster-Nonce":nonce,"X-Mobster-Timestamp":str(stamp),
                    "X-Mobster-Signature":sign(self.key,"request",nonce,stamp,body)},
                    stream=True,allow_redirects=False,timeout=(5,timeout)) as response:
                raw=read_bounded(response,MAX_BODY)
                received=int(response.headers.get("X-Mobster-Timestamp","0"))
                if (abs(self.clock()-received)>WINDOW or not valid_signature(self.key,"response",nonce,
                        received,raw,response.headers.get("X-Mobster-Signature",""))
                        or response.status_code!=200):
                    raise RemoteVerificationUnavailable("verifier unavailable")
                return json.loads(raw)
        except (requests.RequestException,ValueError,TypeError,AttributeError):
            raise RemoteVerificationUnavailable("verifier unavailable") from None

    def preflight(self):
        try:
            result=self._call({"operation":"ready"},5)
            return result.get("ready") is True and type(result.get("maxBytes")) is int and result["maxBytes"]>0
        except (RemoteVerificationUnavailable,AttributeError):
            return False

    def verify(self,transfer,target,version,digest,mime,scanner=None,extractor=None):
        from .upload_outbox_worker import UploadOutboxWorker
        from .immediate_publication import MEDIA
        transfer._check(target)
        try:
            url=transfer.client.generate_presigned_url("get_object",
                Params={"Bucket":target.bucket,"Key":target.key,"VersionId":version},
                ExpiresIn=180,HttpMethod="GET")
            job=validate_job({"url":url,"versionId":version,"sha256":digest,
                              "sizeBytes":target.size_bytes,"mimeType":mime})
        except Exception:
            raise RemoteVerificationUnavailable("source grant unavailable") from None
        result=self._call(job,180)
        if result == {"state":"rejected","sha256":digest,"versionId":version}:
            raise CreatorMediaRejected("media rejected by verifier")
        try:
            if (result["versionId"]!=version or result["sha256"]!=digest
                    or result["publicationState"]!="not_published"
                    or result["detectedMimeType"] not in MEDIA
                    or result["detectedMimeType"]!=("audio/mpeg" if mime=="audio/mp3" else mime)):
                raise ValueError()
            evidence=result["scannerEvidence"]
            if not isinstance(evidence,list) or len(evidence)!=5:
                raise ValueError()
            sha,name,scanner_version,verdict,findings=evidence
            checked=UploadOutboxWorker._validate_evidence({"sha256":sha,"scannerName":name,
                "scannerVersion":scanner_version,"verdict":verdict,"findings":json.loads(findings)},digest)
            if checked[3]!="clean":
                raise ValueError()
            duration=UploadOutboxWorker._validate_metadata_result(
                {"sha256":digest,"durationMs":result["durationMs"]},digest)
            return dict(result,scannerEvidence=checked,durationMs=duration)
        except (KeyError,ValueError,TypeError,RuntimeError):
            raise RemoteVerificationUnavailable("invalid verifier evidence") from None
