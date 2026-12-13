"""Transactional creator publication using the existing ranked catalogue.

Only the backend may inject the delivery readiness check. No production
capacity verifier or deployment wiring is provided by this module.
"""
import hashlib
import json
import re
import uuid

from .creator_cloud_onboarding import CloudConsentError, _owner
from .creator_multipart_service import MultipartConflict, MultipartUnavailable
from .creator_multipart_store import load_multipart_target
from .creator_version_verification import verify_creator_version, CreatorMediaRejected
from .remote_creator_verification import RemoteVerificationUnavailable
from .immediate_publication import STATEMENT
from .storage_location_service import register_pending_location, mark_location_verified


class CreatorPublicationService:
    def __init__(self, multipart, repository_factory, scanner, extractor, delivery_ready, *, remote_verifier=None):
        self.multipart = multipart
        self.repository_factory = repository_factory
        self.scanner, self.extractor = scanner, extractor
        self.delivery_ready = delivery_ready
        self.remote_verifier = remote_verifier

    def verification_ready(self):
        from .worker_readiness import tools_ready
        if self.remote_verifier is not None:
            return self.remote_verifier.preflight()
        return tools_ready(self.scanner,self.extractor)

    def publish(self, owner, upload_id, payload):
        owner, upload_id = _owner(owner), _owner(upload_id)
        if not isinstance(payload, dict) or set(payload) != {"title","sha256","attested"}:
            raise CloudConsentError("invalid publication request")
        title, digest = payload["title"], payload["sha256"]
        if (payload["attested"] is not True or not isinstance(title,str)
                or not 1 <= len(title.strip()) <= 255 or any(ord(c)<32 for c in title)
                or not isinstance(digest,str) or not re.fullmatch(r"[0-9a-f]{64}",digest)):
            raise CloudConsentError("media title, fingerprint and rights attestation required")
        title = title.strip()
        request_hash = hashlib.sha256(json.dumps([title,digest,True],
            separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
        with self.multipart.connect() as db:
            target, subject, state, _, bucket_id = load_multipart_target(db,owner,upload_id,lock=True)
            if state != "completed":
                raise MultipartConflict("transfer not completed")
            repo = self.repository_factory(db)
            with db.cursor() as cur:
                cur.execute("""SELECT request_sha256,state,content_id,failure_code
                    FROM mobster_creator_upload_publication WHERE upload_id=%s""",(upload_id,))
                prior = cur.fetchone()
                if prior:
                    if prior[0] != request_hash:
                        raise MultipartConflict("publication request conflicts")
                    if prior[1] == "rejected":
                        return {"uploadId":upload_id,"state":"rejected","reason":prior[3],
                                "publicationState":"not_published","replayed":True}
                    return {"uploadId":upload_id,"state":"verified",
                            **repo.get_catalogue_asset_status(owner,str(prior[2])),"replayed":True}
                cur.execute("""SELECT s.completed_version_id,i.mime_type
                    FROM mobster_creator_multipart_session s
                    JOIN mobster_creator_multipart_intent i USING(upload_id)
                    WHERE s.upload_id=%s AND s.owner_account_id=%s""",(upload_id,owner))
                version, mime = cur.fetchone()
                if not version:
                    raise MultipartConflict("exact version unavailable")
            self.multipart._verified(owner,target.connection_id,target.provider,subject)
            transfer = self.multipart._transfer(owner,target.connection_id,target.provider,
                                                 subject,target.bucket,bucket_id)
            if self.delivery_ready(transfer,target,version) is not True:
                raise MultipartUnavailable("version-specific delivery unavailable")
            try:
                if self.remote_verifier is not None:
                    verified = self.remote_verifier.verify(transfer,target,version,digest,mime)
                else:
                    verified = verify_creator_version(transfer,target,version,digest,mime,
                                                      self.scanner,self.extractor)
            except RemoteVerificationUnavailable:
                raise MultipartUnavailable("remote verification unavailable; retry later") from None
            except CreatorMediaRejected:
                with db.cursor() as cur:
                    cur.execute("""INSERT INTO mobster_creator_upload_publication
                        (upload_id,request_sha256,media_sha256,version_id,state,failure_code)
                        VALUES (%s,%s,%s,%s,'rejected','verification_failed')""",
                        (upload_id,request_hash,digest,version))
                return {"uploadId":upload_id,"state":"rejected","reason":"verification_failed",
                        "publicationState":"not_published","replayed":False}
            except Exception:
                raise MultipartUnavailable("media verification unavailable; retry later") from None
            detected = verified["detectedMimeType"]
            media_type = detected.split("/",1)[0]
            content_id = str(uuid.uuid4())
            with db.cursor() as cur:
                cur.execute("""INSERT INTO content_item
                    (content_id,creator_account_id,source_type,media_type,mime_type,title,
                     visibility,publication_state,rights_state,moderation_state,safety_state,
                     availability_state,duration_ms)
                    VALUES (%s,%s,'catalogue_asset',%s,%s,%s,'public','draft',
                            'pending','pending','clean','available',%s)""",
                    (content_id,owner,media_type,detected,title,verified["durationMs"]))
                sha,name,scanner_version,verdict,findings = verified["scannerEvidence"]
                cur.execute("""INSERT INTO content_safety_assessment
                    (assessment_id,content_id,sha256,scanner_name,scanner_version,verdict,findings)
                    VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb)""",
                    (str(uuid.uuid4()),content_id,sha,name,scanner_version,verdict,findings))
                location = register_pending_location(db,content_id=content_id,
                    content_sha256=digest,size_bytes=target.size_bytes,mime_type=detected,
                    provider_key=target.provider,provider_class="user_owned",
                    provider_object_ref="creator-upload:"+upload_id,owner_account_id=owner,
                    access_mode="signed",location_role="origin")["storageLocationId"]
                if mark_location_verified(db,location,observed_sha256=digest,
                        observed_size_bytes=target.size_bytes)["state"] != "healthy":
                    raise MultipartUnavailable("verified origin unavailable")
                declaration = repo.submit_asset_rights_declaration(owner,content_id,
                    idempotency_key="creator-rights:"+upload_id,rights_basis="authorized",
                    statement_version=STATEMENT,attested=True)
                cur.execute("""UPDATE content_asset_rights_declaration
                    SET review_state='self_attested' WHERE declaration_id=%s AND review_state='pending'""",
                    (declaration["declarationId"],))
                if cur.rowcount != 1:
                    raise MultipartConflict("rights state changed")
                cur.execute("""UPDATE content_item SET rights_state='cleared',moderation_state='approved',
                    updated_at=now() WHERE content_id=%s AND publication_state='draft' AND safety_state='clean'""",
                    (content_id,))
                if cur.rowcount != 1:
                    raise MultipartConflict("publication state changed")
                repo.publish_catalogue_asset(owner,content_id,idempotency_key="creator-publish:"+upload_id)
                cur.execute("""INSERT INTO mobster_creator_upload_publication
                    (upload_id,request_sha256,media_sha256,version_id,content_id,storage_location_id,state)
                    VALUES (%s,%s,%s,%s,%s,%s,'published')""",
                    (upload_id,request_hash,digest,version,content_id,location))
            return {"uploadId":upload_id,"state":"verified",
                    **repo.get_catalogue_asset_status(owner,content_id),"replayed":False}
