"""Owner-bound multipart lifecycle with backend-verified capacity."""
from datetime import datetime, timedelta, timezone

from .creator_cloud_onboarding import CloudConsentError, _owner
from .creator_multipart import MAX_SIZE
from .creator_multipart_store import load_multipart_target
from .creator_storage_reservations import CapacityEvidence, reserve_creator_capacity
from .creator_storage_router import resolve_creator_transfer


class MultipartUnavailable(CloudConsentError):
    pass


class RejectedMedia(CloudConsentError):
    """Definitive byte or format mismatch, distinct from provider outages."""


class MultipartConflict(CloudConsentError):
    pass


class CreatorMultipartService:
    def __init__(self, connection_factory, store, verify_capacity, *, resolver=resolve_creator_transfer):
        self.connect = connection_factory
        self.store = store
        self.verify_capacity = verify_capacity
        self.resolve = resolver

    def _verified(self, owner, connection_id, provider, subject):
        evidence = self.verify_capacity(owner, connection_id)
        now = datetime.now(timezone.utc)
        if (not isinstance(evidence, CapacityEvidence)
                or (evidence.owner, evidence.connection_id, evidence.provider, evidence.provider_subject)
                    != (owner, connection_id, provider, subject)
                or evidence.spending_control_verified is not True
                or evidence.delivery_verified is not True
                or not isinstance(evidence.observed_at, datetime)
                or evidence.observed_at.tzinfo is None
                or not timedelta(0) <= now-evidence.observed_at <= timedelta(seconds=60)):
            raise MultipartUnavailable("verified storage capacity unavailable")
        return evidence

    def _transfer(self, owner, connection_id, provider, subject, bucket, bucket_id):
        return self.resolve(self.store, owner, connection_id, expected_provider=provider,
            expected_subject=subject, expected_bucket=bucket, expected_bucket_id=bucket_id)

    @staticmethod
    def _status(target, state, expires, completed_parts=None):
        result = {"uploadId":target.upload_id,"state":state,"sizeBytes":target.size_bytes,
                  "partSizeBytes":target.part_size,"partCount":target.part_count,
                  "expiresAt":expires.isoformat(),"publicationState":"not_published"}
        if completed_parts is not None:
            result["completedParts"] = completed_parts
        return result

    def create(self, owner, payload):
        if not isinstance(payload, dict) or set(payload) - {"blockMd5"} != {"uploadId","connectionId","sizeBytes","mimeType"}:
            raise CloudConsentError("invalid multipart request")
        owner, upload_id, connection_id = _owner(owner), _owner(payload["uploadId"]), _owner(payload["connectionId"])
        size, mime = payload["sizeBytes"], payload["mimeType"]
        from .public_media_policy import MEDIA
        if type(size) is not int or not 1 <= size <= MAX_SIZE or not isinstance(mime,str) or mime not in MEDIA:
            raise CloudConsentError("unsupported media")
        # A replay never starts a new remote operation, even if its evidence expired.
        with self.connect() as db, db.cursor() as cur:
            cur.execute("""SELECT r.owner_account_id,r.connection_id,r.size_bytes,i.mime_type
                FROM mobster_creator_storage_reservation r JOIN mobster_creator_multipart_intent i USING(upload_id)
                WHERE r.upload_id=%s""",(upload_id,))
            prior = cur.fetchone()
        if prior:
            if (str(prior[0]),str(prior[1]),int(prior[2]),prior[3]) != (owner,connection_id,size,mime):
                raise MultipartConflict("multipart request conflicts")
            if "blockMd5" in payload:
                with self.connect() as db, db.cursor() as cur:
                    cur.execute("SELECT block_md5 FROM mobster_terabox_manifest WHERE upload_id=%s", (upload_id,))
                    saved = cur.fetchone()
                    if not saved or saved[0] != payload["blockMd5"]:
                        raise MultipartConflict("upload source changed")
            return self.status(owner,upload_id)
        provider, subject, credentials = self.store.read_authorization(owner, connection_id)
        evidence = self._verified(owner, connection_id, provider, subject)
        from .upload_policy import processing_limit
        if size > processing_limit():
            raise MultipartUnavailable("media exceeds configured upload limit")
        bucket, bucket_id = credentials.get("bucket_name"), credentials.get("bucket_id")
        transfer = self._transfer(owner,connection_id,provider,subject,bucket,bucket_id)
        if provider == "terabox":
            transfer.prepare(upload_id, size, mime, payload.get("blockMd5"))
        elif "blockMd5" in payload:
            raise CloudConsentError("unexpected manifest")
        expires = datetime.now(timezone.utc) + timedelta(hours=24)
        with self.connect() as db:
            created = reserve_creator_capacity(db,owner,upload_id,size,evidence)
            if created:
                with db.cursor() as cur:
                    cur.execute("""INSERT INTO mobster_creator_multipart_intent
                        (upload_id,bucket_name,provider_bucket_id,mime_type,expires_at)
                        VALUES (%s,%s,%s,%s,%s)""",(upload_id,bucket,bucket_id,mime,expires))
                    if provider == "terabox":
                        transfer.save_manifest(cur)
        if not created:
            # A concurrent intent or orphan reservation must be inspected, never retried.
            with self.connect() as db, db.cursor() as cur:
                cur.execute("""SELECT mime_type FROM mobster_creator_multipart_intent
                    WHERE upload_id=%s""", (upload_id,))
                concurrent = cur.fetchone()
            if not concurrent or concurrent[0] != mime:
                raise MultipartConflict("upload reservation requires recovery")
            return self.status(owner,upload_id)
        try:
            target = transfer.initiate(upload_id,size,mime,reserved_limit_bytes=size,
                                       spending_control_verified=True)
            with self.connect() as db, db.cursor() as cur:
                cur.execute("""INSERT INTO mobster_creator_multipart_session
                    (upload_id,owner_account_id,connection_id,provider,provider_subject,
                     provider_bucket_id,bucket_name,provider_upload_id,size_bytes,part_size,expires_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (upload_id,owner,connection_id,provider,subject,bucket_id,bucket,
                     target.provider_upload_id,size,target.part_size,expires))
                cur.execute("""UPDATE mobster_creator_multipart_intent SET state='created',
                    updated_at=clock_timestamp() WHERE upload_id=%s AND state='initiating'""",(upload_id,))
            acknowledged = ([p["PartNumber"] for p in transfer.uploaded_parts(target)]
                            if provider == "terabox" else [])
            return self._status(target,"uploading",expires,acknowledged)
        except Exception:
            # Timeout or lost acknowledgement: keep reservation and do not retry.
            with self.connect() as db, db.cursor() as cur:
                cur.execute("""UPDATE mobster_creator_multipart_intent SET state='recovery_required',
                    updated_at=clock_timestamp() WHERE upload_id=%s AND state='initiating'""",(upload_id,))
            raise MultipartUnavailable("upload initiation requires recovery") from None

    def status(self, owner, upload_id):
        owner, upload_id = _owner(owner), _owner(upload_id)
        with self.connect() as db, db.cursor() as cur:
            cur.execute("""SELECT i.state,r.size_bytes,i.expires_at FROM mobster_creator_multipart_intent i
                JOIN mobster_creator_storage_reservation r USING(upload_id)
                WHERE i.upload_id=%s AND r.owner_account_id=%s""",(upload_id,owner))
            intent = cur.fetchone()
            if not intent:
                raise CloudConsentError("multipart session unavailable")
            if intent[0] != "created":
                return {"uploadId":upload_id,"state":intent[0],"sizeBytes":int(intent[1]),
                        "expiresAt":intent[2].isoformat(),"publicationState":"not_published"}
            target,subject,state,expires,bucket_id = load_multipart_target(db,owner,upload_id)
        if state != "uploading" or expires <= datetime.now(timezone.utc):
            return self._status(target,state if state != "uploading" else "expired",expires)
        self._verified(owner,target.connection_id,target.provider,subject)
        transfer = self._transfer(owner,target.connection_id,target.provider,subject,target.bucket,bucket_id)
        parts = transfer.uploaded_parts(target)
        return self._status(target,state,expires,[p["PartNumber"] for p in parts])

    def part(self, owner, upload_id, number):
        owner, upload_id = _owner(owner), _owner(upload_id)
        with self.connect() as db:
            target,subject,state,expires,bucket_id = load_multipart_target(db,owner,upload_id,lock=True)
            if state != "uploading" or expires <= datetime.now(timezone.utc):
                raise MultipartConflict("upload session not accepting parts")
            self._verified(owner,target.connection_id,target.provider,subject)
            transfer = self._transfer(owner,target.connection_id,target.provider,subject,target.bucket,bucket_id)
            return transfer.part_grant(target,number,expires_at=expires)

    def finish(self, owner, upload_id, *, abort=False):
        owner, upload_id = _owner(owner), _owner(upload_id)
        transition, done = ("aborting","aborted") if abort else ("completing","completed")
        with self.connect() as db:
            target,subject,state,expires,bucket_id = load_multipart_target(db,owner,upload_id,lock=True)
            if state == done:
                return self._status(target,state,expires)
            if state != "uploading" or (not abort and expires <= datetime.now(timezone.utc)):
                raise MultipartConflict("upload session requires recovery")
            self._verified(owner,target.connection_id,target.provider,subject)
            transfer = self._transfer(owner,target.connection_id,target.provider,subject,target.bucket,bucket_id)
            if not abort and len(transfer.uploaded_parts(target)) != target.part_count:
                raise MultipartConflict("upload is incomplete")
            with db.cursor() as cur:
                cur.execute("""UPDATE mobster_creator_multipart_session SET state=%s,
                    updated_at=clock_timestamp() WHERE upload_id=%s AND owner_account_id=%s""",
                    (transition,upload_id,owner))
        try:
            if abort:
                transfer.abort(target)
            else:
                completed = transfer.complete(target)
                version = completed.get("VersionId")
                if (not isinstance(version, str) or not 1 <= len(version) <= 1024
                        or version == "null" or any(ord(ch) < 33 or ord(ch) > 126 for ch in version)):
                    raise MultipartUnavailable("exact completed version unavailable")
        except Exception:
            self._mark(owner,upload_id,transition,"recovery_required")
            raise MultipartUnavailable("storage outcome requires recovery") from None
        if abort:
            self._mark(owner,upload_id,transition,done)
        else:
            self._mark_completed(owner,upload_id,version)
        # Aborted and ambiguous attempts retain their reservations until reconciled.
        return self._status(target,done,expires)

    def _mark(self, owner, upload_id, previous, state):
        with self.connect() as db, db.cursor() as cur:
            cur.execute("""UPDATE mobster_creator_multipart_session SET state=%s,
                updated_at=clock_timestamp() WHERE upload_id=%s AND owner_account_id=%s AND state=%s""",
                (state,upload_id,owner,previous))
            if cur.rowcount != 1:
                raise MultipartConflict("multipart state changed")

    def _mark_completed(self, owner, upload_id, version):
        with self.connect() as db, db.cursor() as cur:
            cur.execute("""UPDATE mobster_creator_multipart_session
                SET state='completed',completed_version_id=%s,updated_at=clock_timestamp()
                WHERE upload_id=%s AND owner_account_id=%s AND state='completing'""",
                (version,upload_id,owner))
            if cur.rowcount != 1:
                raise MultipartConflict("multipart state changed")
            # A completed TeraBox object counts against the provider's live quota.
            cur.execute("""UPDATE mobster_creator_storage_reservation SET released_at=now()
                           WHERE upload_id=%s AND owner_account_id=%s AND provider='terabox'""",
                        (upload_id, owner))
