"""Storage.to preparation only. No wire transport or production key vault exists.

The December 9 terms exclude this use without a custom agreement. The
public API also lacks a documented raw read/range and permanent-purge
contract. The supplied transport/journal/vault are explicit test seams,
not fallbacks to scraping, generic URLs, or database-backed keys.
"""
from dataclasses import dataclass,replace,field
from datetime import datetime,timezone,timedelta
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Protocol
from urllib.parse import urlsplit
import uuid
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag
from .ephemeral_api import Problem,check,uid
from .temporary_media_store import PART,validate_media

BLOCK=512*1024
OVERHEAD=28
MAX_BYTES=32*1024**2
MAX_PARTS=16
PROVIDER="story_storage_to"
# Production cannot be activated by configuration alone.
def production_store():
    raise Problem(503,"storage_to_contract_unverified")


def versioned_aad(resource,part,total,number,length):
    return (f"mobster:story-storage-to:v1:{uid(resource)}:{part}:{total}:{number}:{length}").encode("ascii")


def ciphertext_size(size):
    check(type(size) is int and 0<size<=MAX_BYTES,413,"story_storage_limit")
    return size+((size+BLOCK-1)//BLOCK)*OVERHEAD


def encrypt(resource,part,source,target,total,key):
    ciphertext_size(total)
    aes=AESGCM(key)
    left=total
    number=0
    while left:
        length=min(BLOCK,left)
        section=source.read(length)
        check(len(section)==length,422,"story_size_mismatch")
        nonce=os.urandom(12)
        target.write(nonce+aes.encrypt(nonce,section,versioned_aad(resource,part,total,number,length)))
        left-=length
        number+=1
    check(not source.read(1),422,"story_size_mismatch")


def read_range(resource,part,total,key,first,length,fetch):
    ciphertext_size(total)
    check(type(first) is int and type(length) is int and 0<=first<total and
          0<length<=BLOCK and first+length<=total,416,"invalid_range")
    last=first+length-1
    data=[]
    for number in range(first//BLOCK,last//BLOCK+1):
        offset=number*BLOCK
        plain_len=min(BLOCK,total-offset)
        wire_offset=number*(BLOCK+OVERHEAD)
        encrypted=fetch(wire_offset,plain_len+OVERHEAD)
        check(type(encrypted) is bytes and len(encrypted)==plain_len+OVERHEAD,503,"story_ciphertext_size")
        try:
            plain=AESGCM(key).decrypt(encrypted[:12],encrypted[12:],
                                  versioned_aad(resource,part,total,number,plain_len))
        except InvalidTag as exc:
            raise Problem(503,"story_ciphertext_invalid") from exc
        data.append(plain[max(first-offset,0):min(last-offset+1,plain_len)])
    result=b"".join(data)
    check(len(result)==length,503,"story_ciphertext_size")
    return result


@dataclass(frozen=True)
class Receipt:
    resource: str
    part: str
    size: int
    digest: bytes=field(repr=False)
    filename: str
    state: str="intent"
    file_id: str|None=field(repr=False,default=None)
    owner_token: str|None=field(repr=False,default=None)
    r2_key: str|None=field(repr=False,default=None)


class ReceiptJournal(Protocol):
    """Durable atomic insert/update, immutable receipts, one writer per key.

    Do not persist crypto keys here; a restorable database defeats erasure.
    """
    def create(self,receipt): ...
    def save(self,receipt): ...
    def get(self,resource,part): ...
    def list(self,resource): ...


class ErasableKeyVault(Protocol):
    """Per-object keys, random and independently erasable, no recoverable copies."""
    def create(self,resource,part): ...
    def get(self,resource,part): ...
    def destroy(self,resource,part): ...


class InjectedContract(Protocol):
    # Tests inject this protocol. No production implementation is shipped.
    # Request paths below are ONLY from the published REST API.
    def api(self,method,path,headers,body): ...
    def put(self,url,headers,body,length): ...
    # These two primitives are NOT publicly documented Storage.to REST endpoints.
    # They must remain synthetic until the provider supplies an approved contract.
    def raw_range(self,file_id,owner_token,offset,length): ...
    def irreversible_purge_proof(self,receipt): ...


def _file_id(value):
    check(isinstance(value,str) and re.fullmatch(r"[A-Za-z0-9]{9}",value),503,"story_provider_file_id")
    return value


def _token(value):
    check(isinstance(value,str) and 8<=len(value)<=4096 and value.startswith("owner_")
          and all(33<=ord(ch)<=126 for ch in value),503,"story_provider_owner_token")
    return value


def _expiry(value):
    check(isinstance(value,str) and len(value)<=40,503,"story_provider_expiry")
    try:
        when=datetime.fromisoformat(value.replace("Z","+00:00"))
        now=datetime.now(timezone.utc)
        check(when.tzinfo is not None and now+timedelta(hours=30)<=when<=now+timedelta(days=3,minutes=5),
              503,"story_provider_expiry")
    except (ValueError,TypeError) as exc:
        raise Problem(503,"story_provider_expiry") from exc


def _upload_destination(value,headers):
    check(isinstance(value,str) and len(value)<=4096 and isinstance(headers,dict),503,"story_provider_upload")
    try:
        url=urlsplit(value)
        hostname=url.hostname or ""
        check(url.scheme=="https" and url.port in (None,443) and not url.username and not url.password
              and not url.fragment and url.query and url.path.startswith("/")
              and (hostname=="r2.cloudflarestorage.com" or hostname.endswith(".r2.cloudflarestorage.com")),
              503,"story_provider_upload")
        result={}
        for name,values in headers.items():
            check(isinstance(name,str) and name.lower() in ("host","content-type") and
                  isinstance(values,list) and len(values)==1 and isinstance(values[0],str)
                  and all(32<=ord(ch)<127 for ch in values[0]),503,"story_provider_upload")
            if name.lower()=="host":
                check(values[0]==hostname,503,"story_provider_upload")
            elif name.lower()=="content-type":
                check(values[0]=="application/octet-stream",503,"story_provider_upload")
            result[name]=values[0]
        return value,result
    except ValueError as exc:
        raise Problem(503,"story_provider_upload") from exc


class StorageToStoryPreview:
    """Synthetic adapter contract; no production factory can instantiate it.

    Caller must serialize writers and commit resource reservations before
    invoking. Budgets are injected, and MUST persist before remote dispatch
    in any future production implementation. A lost response is quarantined
    rather than creating another remote resource.
    """
    def __init__(self,transport,journal,vault,budget,visit_token):
        check(isinstance(visit_token,str) and 32<=len(visit_token)<=128 and visit_token.isascii()
              and visit_token.isalnum(),503,"story_provider_token")
        self.transport,self.journal,self.vault,self.budget=transport,journal,vault,budget
        self.visit_token=visit_token

    def _save(self,row,**changes):
        updated=replace(row,**changes)
        self.journal.save(updated)
        return updated

    def _api(self,method,path,body=None,owner_token=None):
        headers={"X-Visitor-Token":self.visit_token}
        if owner_token:
            headers["X-Owner-Token"]=_token(owner_token)
        self.budget("api",1)
        # Transport errors intentionally preserve uncertain journal states.
        return self.transport.api(method,path,headers,body)

    def _json(self,method,path,body=None,owner_token=None):
        status,result=self._api(method,path,body,owner_token)
        check(status in (200,201) and isinstance(result,dict) and result.get("success") is True,
              503,"story_provider_unavailable")
        return result

    def _put(self,resource,part,source,size,digest):
        resource=uid(resource)
        part=str(part)
        check(part=="verified" or (part.isascii() and part.isdecimal() and 1<=int(part)<=MAX_PARTS),
              503,"story_provider_part")
        length=ciphertext_size(size)
        check(type(digest) is bytes and len(digest)==32,503,"story_digest")
        previous=self.journal.get(resource,part)
        if previous:
            check(previous.state=="ready" and previous.size==size and previous.digest==digest,
                  409,"story_provider_uncertain")
            check(self.vault.get(resource,part) is not None,503,"story_key_unavailable")
            return
        row=Receipt(resource,part,size,digest,uuid.uuid4().hex+".bin")
        # Intent MUST be committed before dispatch. Unknown response must
        # not create a second placeholder or write.
        self.journal.create(row)
        key=self.vault.create(resource,part)
        check(type(key) is bytes and len(key)==32,503,"story_key_unavailable")
        with tempfile.TemporaryFile(prefix="mobster-story-cipher-") as encrypted:
            encrypt(resource,part,source,encrypted,size,key)
            encrypted.seek(0)
            metadata={"filename":row.filename,"content_type":"application/octet-stream"}
            result=self._json("POST","/file/reserve",metadata)
            file=result["file"]
            row=self._save(row,file_id=_file_id(file["id"]),owner_token=_token(result["owner_token"]),
                           state="reserved")
            _expiry(file["expires_at"])
            result=self._json("POST","/upload/init",dict(metadata,size=length))
            check(result.get("type")=="single",503,"story_provider_upload")
            r2_key=result.get("r2_key")
            check(isinstance(r2_key,str) and 1<=len(r2_key)<=1024 and all(33<=ord(ch)<=126 for ch in r2_key),
                  503,"story_provider_upload")
            row=self._save(row,r2_key=r2_key,state="put_pending")
            url,headers=_upload_destination(result.get("upload_url"),result.get("headers"))
            self.budget("upload_bytes",length)
            self.budget("put",1)
            status=self.transport.put(url,headers,encrypted,length)
            check(status in (200,201,204),503,"story_provider_upload")
            row=self._save(row,state="confirm_pending")
            result=self._json("POST","/upload/confirm",dict(metadata,size=length,r2_key=r2_key,
                                file_id=row.file_id),row.owner_token)
            file=result["file"]
            check(_file_id(file["id"])==row.file_id and file.get("size")==length,
                  503,"story_provider_confirmation")
            _expiry(file["expires_at"])
            row=self._save(row,owner_token=_token(result["owner_token"]),state="ready")
        # No provider URLs are returned, persisted, or passed to the caller.

    def stage(self,resource,number,data):
        import io
        check(type(number) is int and 1<=number<=MAX_PARTS and type(data) is bytes and 0<len(data)<=PART)
        self._put(resource,str(number),io.BytesIO(data),len(data),hashlib.sha256(data).digest())

    def _read(self,row,offset,length):
        check(row is not None and row.state=="ready" and row.file_id and row.owner_token,503,"story_provider_unavailable")
        key=self.vault.get(row.resource,row.part)
        check(type(key) is bytes and len(key)==32,404,"story_key_unavailable")
        def get(wire_offset,wire_length):
            self.budget("download_bytes",wire_length)
            self.budget("get",1)
            return self.transport.raw_range(row.file_id,row.owner_token,wire_offset,wire_length)
        return read_range(row.resource,row.part,row.size,key,offset,length,get)

    def verify(self,resource,parts,digest,mime):
        resource=uid(resource)
        check(type(parts) is int and 1<=parts<=MAX_PARTS)
        actual=hashlib.sha256()
        with tempfile.TemporaryFile(prefix="mobster-story-plain-") as body:
            path=Path("/proc/self/fd")/str(body.fileno())
            check(path.exists(),503,"unsafe_storage")
            for number in range(1,parts+1):
                row=self.journal.get(resource,str(number))
                check(row and row.state=="ready",409,"missing_parts")
                for offset in range(0,row.size,BLOCK):
                    data=self._read(row,offset,min(BLOCK,row.size-offset))
                    actual.update(data)
                    body.write(data)
                    ciphertext_size(body.tell())
            check(actual.digest()==digest,422,"digest_mismatch")
            body.flush()
            size=body.tell()
            body.seek(0)
            try:
                duration=validate_media(path,mime,pass_fds=(body.fileno(),))
            except (ValueError,KeyError,OSError,subprocess.SubprocessError,OverflowError,RuntimeError) as exc:
                raise Problem(415,"invalid_media") from exc
            body.seek(0)
            self._put(resource,"verified",body,size,digest)
            # Prove the immutable final ciphertext is actually retrievable
            # and decrypts to the committed digest before publication.
            final=self.journal.get(resource,"verified")
            readback=hashlib.sha256()
            for offset in range(0,size,BLOCK):
                readback.update(self._read(final,offset,min(BLOCK,size-offset)))
            check(readback.digest()==digest,503,"story_ciphertext_invalid")
            return duration

    def read(self,resource,offset,length):
        return self._read(self.journal.get(uid(resource),"verified"),offset,length)

    def _remove(self,rows):
        # Revoke the ability to decrypt BEFORE asking an external service
        # for deletion; provider recovery alone cannot restore plaintext.
        for row in rows:
            self.vault.destroy(row.resource,row.part)
            check(self.vault.get(row.resource,row.part) is None,503,"story_key_not_erased")
        remaining=[]
        for row in rows:
            if row.state=="purged":
                continue
            if not row.file_id or not row.owner_token:
                remaining.append(row)
                continue
            status,_=self._api("DELETE","/file/"+_file_id(row.file_id),owner_token=row.owner_token)
            # DELETE or 404 alone is NOT irreversible purge confirmation.
            if status not in (200,204,404) or not self.transport.irreversible_purge_proof(row):
                remaining.append(row)
                continue
            # Scrub provider capabilities only after positive irreversible proof.
            self._save(row,state="purged",owner_token=None,r2_key=None)
        check(not remaining,503,"story_cleanup_incomplete")

    def clear_parts(self,resource):
        resource=uid(resource)
        final=self.journal.get(resource,"verified")
        check(final and final.state=="ready",503,"verified_media_missing")
        self._remove([r for r in self.journal.list(resource) if r.part!="verified"])

    def remove(self,resource):
        self._remove(list(self.journal.list(uid(resource))))
