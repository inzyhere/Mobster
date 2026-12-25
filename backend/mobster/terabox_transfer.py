"""Resumable TeraBox transfer. OAuth credentials never enter a part grant."""
import hashlib
import json
import re
import time
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import requests

from .creator_multipart import MultipartTarget
from .creator_multipart_service import MultipartConflict, MultipartUnavailable, RejectedMedia
from .creator_multipart_store import load_multipart_target
from .neon_object_storage import NeonObjectStorage
from .terabox import PART, request, require, text, trusted_url

BLOCK = 1024**2
EXTENSIONS = {"video/mp4": "mp4", "video/webm": "webm", "audio/mpeg": "mp3",
              "audio/mp3": "mp3", "image/png": "png", "image/jpeg": "jpg",
              "image/webp": "webp", "image/gif": "gif"}


def relay_part(service, owner, upload_id, environ):
    require(environ.get("CONTENT_TYPE") == "application/octet-stream")
    number = int(environ.get("HTTP_X_PART_NUMBER", "0"))
    length = int(environ.get("CONTENT_LENGTH", "0"))
    require(0 < length <= PART)
    with service.connect() as db:
        target, subject, state, expires, namespace = load_multipart_target(db, owner, upload_id, lock=True)
        require(target.provider == "terabox" and length == target.part_length(number))
        if state != "uploading" or expires <= datetime.now(timezone.utc):
            raise MultipartConflict("session closed")
        transfer = service._transfer(owner, target.connection_id, target.provider, subject,
                                     target.bucket, namespace)
        body = environ["wsgi.input"].read(length)
        require(len(body) == length)
        transfer.send(db, target, number, body)
        return {"partNumber": number, "sizeBytes": length}


class Transfer:
    def __init__(self, cloud, owner, cid, *, expected_provider, expected_subject,
                 expected_bucket, expected_bucket_id):
        require(expected_provider == "terabox" and expected_bucket == "terabox"
                and expected_bucket_id == cloud.namespace and cloud.approved(expected_subject))
        self.cloud, self.owner, self.cid = cloud, owner, cid
        subject, self.api, self.upload, self.token = cloud.session(owner, cid)
        require(subject == expected_subject)

    def _check(self, target):
        require((target.owner, target.connection_id, target.provider, target.bucket, target.part_size)
                == (self.owner, self.cid, "terabox", "terabox", PART))

    def prepare(self, upload_id, size, mime, blocks):
        require(isinstance(blocks, list) and len(blocks) == (size + PART - 1) // PART and
                all(isinstance(b, str) and re.fullmatch("[0-9a-f]{32}", b) for b in blocks))
        self.upload_id = upload_id
        self.path = f"{self.cloud.root}/{upload_id}.{EXTENSIONS[mime]}"
        self.blocks = blocks

    def save_manifest(self, cur):
        cur.execute("""INSERT INTO mobster_terabox_manifest(upload_id,remote_path,block_md5)
            VALUES(%s,%s,%s)""", (self.upload_id, self.path, self.blocks))

    def manifest(self, target):
        self._check(target)
        with self.cloud.connect() as db, db.cursor() as cur:
            cur.execute("""SELECT remote_path,block_md5,received,block_sha256
                FROM mobster_terabox_manifest WHERE upload_id=%s""", (target.upload_id,))
            path, blocks, received, hashes = cur.fetchone()
        require(path in {f"{self.cloud.root}/{target.upload_id}.{ext}" for ext in EXTENSIONS.values()}
                and len(blocks) == target.part_count)
        return path, blocks, received, hashes

    def call(self, action, *, form=None, **query):
        return request("POST" if form else "GET", self.api + "/openapi/api/" + action,
                       params=dict(query, access_tokens=self.token), data=form)

    def form(self, path, blocks, size):
        return dict(path=path, target_path=self.cloud.root, size=str(size),
                    local_mtime=str(int(time.time())), block_list=json.dumps(blocks, separators=(",", ":")))

    def initiate(self, upload_id, size_bytes, mime_type, *, reserved_limit_bytes, spending_control_verified):
        require(spending_control_verified is True and size_bytes <= reserved_limit_bytes
                and upload_id == self.upload_id)
        data = self.call("precreate", form=dict(self.form(self.path, self.blocks, size_bytes), autoinit="1"))
        # The documented return_type=2 is a pre-existing cloud object,
        # not a fresh Mobster upload. Never adopt or overwrite it; the
        # multipart service holds ambiguous initiation for reconciliation.
        require(type(data.get("return_type")) is int and data["return_type"] == 1
                and data.get("path") == self.path)
        remote = text(data.get("uploadid"))
        requested = data.get("block_list")
        require(isinstance(requested, list))
        # TeraBox documents an empty block list as [0], not an indication
        # that every shard was uploaded. For a multipart response with no
        # explicit list, conservatively hold the session for reconciliation.
        if not requested:
            require(len(self.blocks) == 1)
            requested = [0]
        require(all(type(i) in (int, str) and re.fullmatch(r"[0-9]{1,12}", str(i))
                and int(i) < len(self.blocks) for i in requested))
        # Only skip parts that the provider explicitly reports as already present.
        missing = {int(n) for n in requested}
        require(len(missing) == len(requested))
        received = [n + 1 for n in range(len(self.blocks)) if n not in missing]
        if received:
            with self.cloud.connect() as db, db.cursor() as cur:
                cur.execute("UPDATE mobster_terabox_manifest SET received=%s WHERE upload_id=%s",
                            (received, upload_id))
        return MultipartTarget(self.owner, self.cid, upload_id, "terabox", "terabox", remote, size_bytes, PART)

    def uploaded_parts(self, target):
        return [{"PartNumber": n} for n in self.manifest(target)[2]]

    def part_grant(self, target, number, *, expires_at):
        self._check(target)
        return {"method": "POST", "transport": "mobster_chunk", "partNumber": number,
                "sizeBytes": target.part_length(number), "offset": (number - 1) * PART}

    def send(self, db, target, number, body):
        path, blocks, received, _ = self.manifest(target)
        digest = hashlib.md5(body, usedforsecurity=False).hexdigest()
        require(digest == blocks[number - 1])
        if number in received:
            return
        self.cloud.charge(len(body))
        result = request("POST", self.upload + "/rest/2.0/pcs/superfile2",
                         params=dict(method="upload", app_id=250528, path=path,
                                     uploadid=target.provider_upload_id, partseq=number - 1,
                                     access_tokens=self.token),
                         files={"file": (path.rsplit("/", 1)[1], body, "application/octet-stream")})
        require(result.get("md5") == digest and result.get("uploadid") == target.provider_upload_id
                and type(result.get("partseq")) is int and result["partseq"] == number - 1)
        with db.cursor() as cur:
            cur.execute("""UPDATE mobster_terabox_manifest SET received=array_append(received,%s::int)
                WHERE upload_id=%s""", (number, target.upload_id))

    def abort(self, target):
        # Invalidate the local session. Never delete a path in a user's account.
        self._check(target)

    def complete(self, target):
        path, blocks, received, _ = self.manifest(target)
        require(sorted(received) == list(range(1, len(blocks) + 1)))
        # rtype is a documented form field: 0 fails on an existing path.
        # The default (1) renames on collision, leaving an untracked object.
        # Never allow a provider to rename, replace or adopt creator files.
        result = self.call("create", form=dict(self.form(path, blocks, target.size_bytes),
                           uploadid=target.provider_upload_id, rtype="0"))
        file_id = str(result["fs_id"])
        require(file_id.isdigit() and result.get("path") == path and result.get("size") == target.size_bytes)
        # File ID alone is mutable. Delivery also checks every SHA-256 block.
        return {"VersionId": file_id}

    def hide(self, target):
        self._check(target)
        with self.cloud.connect() as db, db.cursor() as cur:
            cur.execute("""UPDATE content_item SET availability_state='unavailable',updated_at=now()
                WHERE availability_state='available' AND content_id IN
                (SELECT content_id FROM mobster_creator_upload_publication WHERE upload_id=%s)""",
                        (target.upload_id,))

    def link(self, target, version):
        path = self.manifest(target)[0]
        metadata = self.call("filemetas", target=json.dumps([path.replace("/", "%2F")]), dlink="1")
        files = metadata.get("info", metadata.get("list"))
        require(isinstance(files, list))
        if (len(files) != 1 or str(files[0]["fs_id"]) != version or files[0]["size"] != target.size_bytes
                or files[0]["isdir"] != 0 or files[0]["path"] != path):
            self.hide(target)
            raise MultipartUnavailable("original file unavailable")
        item = files[0]
        link = item.get("dlink")
        if not link:
            links = self.call("download", fidlist=json.dumps([int(version)]), type="dlink")["dlink"]
            require(len(links) == 1 and str(links[0]["fs_id"]) == version)
            link = links[0]["dlink"]
        trusted_url(link)
        require("access_tokens" not in parse_qs(urlsplit(link).query, keep_blank_values=True))
        return link

    def read(self, target, version, start, end):
        url = self.link(target, version)
        self.cloud.charge(end - start + 1)
        try:
            with requests.get(url, params={"access_tokens": self.token}, stream=True,
                              headers={"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"},
                              timeout=(5, 25), allow_redirects=False) as reply:
                require(reply.status_code == 206 and reply.headers.get("Content-Range") ==
                        f"bytes {start}-{end}/{target.size_bytes}" and
                        reply.headers.get("Content-Encoding", "identity") == "identity" and
                        int(reply.headers["Content-Length"]) == end - start + 1)
                remaining = end - start + 1
                for chunk in reply.iter_content(BLOCK):
                    require(len(chunk) == min(BLOCK, remaining))
                    remaining -= len(chunk)
                    yield chunk
                require(remaining == 0)
        except requests.RequestException:
            raise MultipartUnavailable("TeraBox media unavailable") from None

    def verify(self, db, target, version, digest, mime):
        observed = hashlib.sha256()
        hashes = []
        for chunk in self.read(target, version, 0, target.size_bytes - 1):
            if not hashes:
                detected = NeonObjectStorage._detect_mime(chunk[:8192])
                if detected != ("audio/mpeg" if mime == "audio/mp3" else mime):
                    raise RejectedMedia("unsupported_format")
            hashes.append(hashlib.sha256(chunk).hexdigest())
            observed.update(chunk)
        require(hashes)
        if observed.hexdigest() != digest:
            raise RejectedMedia("digest_mismatch")
        with db.cursor() as cur:
            cur.execute("UPDATE mobster_terabox_manifest SET block_sha256=%s WHERE upload_id=%s",
                        (hashes, target.upload_id))
        return detected
