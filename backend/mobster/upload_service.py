"""Provider-neutral resumable upload orchestration.

The configured storage adapter must issue short-lived scoped upload instructions and
inspect completed objects using trusted server-side metadata/bytes. Client MIME and
hash values are claims only. This module never serves upload bytes itself.
"""
import hashlib
import json
import re
import uuid
from datetime import datetime, timedelta, timezone

from .storage_provider import UploadStorageProvider
from .storage_lifecycle import quota_limits, reserve_capacity
from .upload_policy import MAX_UPLOAD_FILE_BYTES, processing_limit


_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_MIME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9!#$&^_.+-]{0,126}/[a-zA-Z0-9][a-zA-Z0-9!#$&^_.+-]{0,126}$")


class UploadError(Exception):
    pass


class UploadIdempotencyConflict(UploadError):
    pass


class UploadNotFound(UploadError):
    pass


class UploadTooLarge(UploadError):
    pass


class UploadStorageUnavailable(UploadError):
    pass


def _canonical_uuid(value, label):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("valid " + label + " is required")


def _mime_media_type(mime):
    mime = (mime or "").lower().split(";", 1)[0].strip()
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    return "file"


def _validate_transfer_expiry(transfer):
    """Require a bounded write URL so safety jobs can wait for it to expire."""
    if not isinstance(transfer, dict):
        raise UploadStorageUnavailable("storage adapter returned invalid transfer instructions")
    lifetime = transfer.get("expiresInSeconds")
    if (not isinstance(lifetime, int) or isinstance(lifetime, bool)
            or not 1 <= lifetime <= 3600):
        raise UploadStorageUnavailable(
            "storage upload URL lifetime must be explicitly bounded to 3600 seconds"
        )
    return transfer


class PostgresUploadCoordinator:
    """Coordinates DB sessions with an injected object-storage adapter.

    Adapter contract:
      create_resumable_upload(upload_id, object_key, expected_size_bytes,
                              declared_mime_type, expires_at) -> {
          provider, storage_upload_id, object_key, transfer
      }
      get_upload_instructions(upload_id, storage_upload_id, object_key) -> transfer
      inspect_completed_upload(storage_upload_id, object_key) -> {
          actual_size_bytes, sha256, detected_mime_type, object_version
      }
      abort_upload(storage_upload_id, object_key) -> None

    inspect_completed_upload must calculate/verify metadata from the stored object,
    not echo values supplied by the client.
    """

    def __init__(self, connection, storage: UploadStorageProvider, *, max_size_bytes=MAX_UPLOAD_FILE_BYTES,
                 session_ttl=timedelta(hours=24)):
        if storage is None:
            raise UploadStorageUnavailable("a configured storage adapter is required")
        if not callable(getattr(storage, "create_resumable_upload", None)):
            raise ValueError("storage adapter does not support resumable uploads")
        if not callable(getattr(storage, "inspect_completed_upload", None)):
            raise ValueError("storage adapter must inspect completed objects")
        if not callable(getattr(storage, "get_upload_instructions", None)):
            raise ValueError("storage adapter must issue resumable transfer instructions")
        self.connection = connection
        self.storage = storage
        self.max_size_bytes = min(int(max_size_bytes), MAX_UPLOAD_FILE_BYTES)
        if self.max_size_bytes < 1:
            raise ValueError("max_size_bytes must be positive")
        if not isinstance(session_ttl, timedelta) or session_ttl <= timedelta(0):
            raise ValueError("session_ttl must be a positive timedelta")
        self.session_ttl = session_ttl
        self.owner_quota, self.total_quota = quota_limits()

    def create_session(self, creator_account_id, *, idempotency_key, display_name,
                       declared_mime_type, size_bytes, visibility="private"):
        creator_id = _canonical_uuid(creator_account_id, "creator account ID")
        if not isinstance(idempotency_key, str) or not 16 <= len(idempotency_key) <= 128:
            raise ValueError("Idempotency-Key must be 16 to 128 characters")
        if not isinstance(display_name, str):
            raise ValueError("displayName is required")
        display_name = display_name.strip()
        if not display_name or len(display_name) > 255 or any(ord(ch) < 32 for ch in display_name):
            raise ValueError("displayName must be 1 to 255 printable characters")
        if not isinstance(declared_mime_type, str) or not _MIME.fullmatch(declared_mime_type.strip()):
            raise ValueError("declaredMimeType must be a valid MIME type")
        declared_mime_type = declared_mime_type.strip().lower()
        if not isinstance(size_bytes, int) or isinstance(size_bytes, bool) or size_bytes < 1:
            raise ValueError("sizeBytes must be a positive integer")
        if size_bytes > min(self.max_size_bytes, processing_limit()):
            raise UploadTooLarge("sizeBytes exceeds the configured upload limit")
        if visibility not in {"private", "unlisted", "public"}:
            raise ValueError("unsupported content visibility")

        request = {
            "displayName": display_name,
            "declaredMimeType": declared_mime_type,
            "sizeBytes": size_bytes,
            "visibility": visibility,
        }
        digest = hashlib.sha256(
            json.dumps(request, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        with self.connection.cursor() as cur:
            cur.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (creator_id + ":" + idempotency_key,),
            )
            cur.execute(
                """SELECT upload_id, request_digest, storage_provider, storage_upload_id,
                          storage_object_key, state, expires_at, content_id, expected_size_bytes
                   FROM fluxhub_upload_session
                   WHERE creator_account_id = %s AND idempotency_key = %s
                   FOR UPDATE""",
                (creator_id, idempotency_key),
            )
            prior = cur.fetchone()
            if prior:
                if prior[1].strip() != digest:
                    raise UploadIdempotencyConflict("Idempotency-Key was used for a different upload request")
                if prior[5] in {"created", "uploading"} and prior[6] <= datetime.now(timezone.utc):
                    cur.execute(
                        """UPDATE fluxhub_upload_session SET state = 'expired', updated_at = now()
                           WHERE upload_id = %s AND state IN ('created','uploading')""",
                        (prior[0],),
                    )
                    return self._session_response(
                        prior[0], "expired", prior[6], prior[7], None, replayed=True
                    )
                transfer = None
                if prior[5] in {"created", "uploading"}:
                    configured_provider = getattr(self.storage, "PROVIDER", None)
                    if configured_provider is not None and configured_provider != prior[2]:
                        raise UploadStorageUnavailable("original upload storage provider unavailable")
                    try:
                        bounded = getattr(self.storage, "get_bounded_upload_instructions", None)
                        if callable(bounded):
                            transfer = bounded(prior[0], prior[3], prior[4], prior[8])
                        else:
                            transfer = self.storage.get_upload_instructions(prior[0], prior[3], prior[4])
                    except Exception as exc:
                        raise UploadStorageUnavailable("storage provider could not resume the upload") from exc
                    transfer = _validate_transfer_expiry(transfer)
                return self._session_response(
                    prior[0], prior[5], prior[6], prior[7], transfer, replayed=True,
                )

            if not reserve_capacity(cur, creator_id, size_bytes,
                                    owner_limit=self.owner_quota,total_limit=self.total_quota):
                raise UploadTooLarge("Upload storage quota reached")
            upload_id = str(uuid.uuid4())
            expires_at = datetime.now(timezone.utc) + self.session_ttl
            object_key = "private/mobster/" + creator_id + "/" + upload_id
            try:
                target = self.storage.create_resumable_upload(
                    upload_id=upload_id,
                    object_key=object_key,
                    expected_size_bytes=size_bytes,
                    declared_mime_type=declared_mime_type,
                    expires_at=expires_at,
                )
            except Exception as exc:
                raise UploadStorageUnavailable("storage provider could not create the upload session") from exc
            if not isinstance(target, dict):
                raise UploadStorageUnavailable("storage adapter returned an invalid upload target")
            provider = target.get("provider")
            storage_upload_id = target.get("storage_upload_id")
            returned_key = target.get("object_key")
            transfer = target.get("transfer")
            if (not all(isinstance(v, str) and v for v in (provider, storage_upload_id, returned_key))
                    or len(provider) > 64 or len(storage_upload_id) > 512 or len(returned_key) > 1024):
                raise UploadStorageUnavailable("storage adapter omitted required upload identifiers or transfer instructions")
            transfer = _validate_transfer_expiry(transfer)
            if returned_key != object_key:
                raise UploadStorageUnavailable("storage adapter changed the reserved object key")
            cur.execute(
                """INSERT INTO fluxhub_upload_session
                   (upload_id, creator_account_id, idempotency_key, request_digest,
                    display_name, declared_mime_type, expected_size_bytes, visibility,
                    storage_provider, storage_upload_id, storage_object_key, state, expires_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'uploading',%s)""",
                (upload_id, creator_id, idempotency_key, digest, display_name,
                 declared_mime_type, size_bytes, visibility, provider,
                 storage_upload_id, object_key, expires_at),
            )
        return self._session_response(
            upload_id, "uploading", expires_at, None, transfer, replayed=False
        )

    @staticmethod
    def _session_response(upload_id, state, expires_at, content_id, transfer, *, replayed):
        return {
            "uploadId": str(upload_id),
            "state": state,
            "expiresAt": expires_at.isoformat() if isinstance(expires_at, datetime) else str(expires_at),
            "contentId": str(content_id) if content_id else None,
            "transfer": transfer,
            "replayed": replayed,
        }

    def finalize(self, creator_account_id, upload_id, *, idempotency_key, sha256,
                 immediate=None, attestation=None, repository=None, video_hints=None, custom_thumbnail=None, post_job=None, profile_avatar=False, automatic_thumbnail=None):
        if automatic_thumbnail is not None and (profile_avatar or post_job is not None or
                custom_thumbnail is not None or immediate is None):
            raise ValueError("invalid automatic video thumbnail")
        if profile_avatar and (immediate is None or attestation is not True or
                post_job is not None or custom_thumbnail is not None or video_hints is not None):
            raise ValueError("invalid profile photo publication")
        if post_job is not None:
            post_job = _canonical_uuid(post_job, "post job")
            if immediate is None or custom_thumbnail is not None:
                raise ValueError("invalid post transfer")
        creator_id = _canonical_uuid(creator_account_id, "creator account ID")
        upload_id = _canonical_uuid(upload_id, "upload ID")
        if not isinstance(idempotency_key, str) or not 16 <= len(idempotency_key) <= 128:
            raise ValueError("Idempotency-Key must be 16 to 128 characters")
        if not isinstance(sha256, str) or not _SHA256.fullmatch(sha256.lower()):
            raise ValueError("sha256 must contain exactly 64 hexadecimal characters")
        sha256 = sha256.lower()

        with self.connection.cursor() as cur:
            cur.execute(
                """SELECT display_name, declared_mime_type, expected_size_bytes, visibility,
                          storage_upload_id, storage_object_key, storage_provider, state, finalize_idempotency_key,
                          content_id, expires_at, failure_code
                   FROM fluxhub_upload_session
                   WHERE upload_id = %s AND creator_account_id = %s
                   FOR UPDATE""",
                (upload_id, creator_id),
            )
            row = cur.fetchone()
            if not row:
                raise UploadNotFound("upload session was not found")
            (display_name, declared_mime, expected_size, visibility, storage_upload_id,
             object_key, row_provider, state, prior_key, content_id, expires_at, failure_code) = row
            if profile_avatar and (visibility != "private" or declared_mime != "image/jpeg" or
                    not 1 <= expected_size <= 45 * 1024):
                raise ValueError("profile photo requires a private bounded JPEG upload")
            if custom_thumbnail is not None:
                if immediate is None or not declared_mime.startswith(("video/", "audio/")):
                    raise ValueError("custom artwork requires public audio or video")
                from .custom_video_thumbnail import validate_shape
                validate_shape(custom_thumbnail, declared_mime)
            if state in {"verified", "rejected"}:
                if prior_key != idempotency_key:
                    raise UploadIdempotencyConflict("upload was already finalized with another key")
                if state == "rejected":
                    return {
                        "uploadId": upload_id, "state": "rejected",
                        "reason": failure_code, "replayed": True,
                    }
                if immediate is not None:
                    current = repository.get_catalogue_asset_status(creator_id, content_id)
                    return {"uploadId": upload_id, "state": "verified", **current, "replayed": True}
                return {
                    "uploadId": upload_id, "state": "verified",
                    "contentId": str(content_id), "safetyState": "pending",
                    "publicationState": "draft", "replayed": True,
                }
            if state in {"expired", "aborted"}:
                raise ValueError("upload session cannot be finalized in its current state")
            if expires_at <= datetime.now(timezone.utc):
                cur.execute(
                    """UPDATE fluxhub_upload_session
                       SET state = 'expired', updated_at = now()
                       WHERE upload_id = %s""",
                    (upload_id,),
                )
                return {"uploadId": upload_id, "state": "expired", "replayed": False}
            if prior_key and prior_key != idempotency_key:
                raise UploadIdempotencyConflict("upload finalization key does not match prior attempt")
            configured_provider = getattr(self.storage, "PROVIDER", None)
            if configured_provider is not None and configured_provider != row_provider:
                raise UploadStorageUnavailable("original upload storage provider unavailable")

            try:
                verified = self.storage.inspect_completed_upload(
                    storage_upload_id=storage_upload_id,
                    object_key=object_key,
                )
            except Exception as exc:
                raise UploadStorageUnavailable("storage object is not complete or could not be inspected") from exc
            if not isinstance(verified, dict):
                raise UploadStorageUnavailable("storage adapter returned invalid object metadata")
            actual_size = verified.get("actual_size_bytes")
            actual_hash = verified.get("sha256")
            detected_mime = verified.get("detected_mime_type")
            object_version = verified.get("object_version")
            if not isinstance(actual_size, int) or isinstance(actual_size, bool) or actual_size != expected_size:
                cur.execute(
                    """UPDATE fluxhub_upload_session
                       SET state = 'rejected', finalize_idempotency_key = %s, failure_code = %s,
                           finalized_at = now(), updated_at = now()
                       WHERE upload_id = %s""",
                    (idempotency_key, "size_mismatch", upload_id),
                )
                return {"uploadId": upload_id, "state": "rejected", "reason": "size_mismatch", "replayed": False}
            if not isinstance(actual_hash, str) or not _SHA256.fullmatch(actual_hash.lower()) or actual_hash.lower() != sha256:
                cur.execute(
                    """UPDATE fluxhub_upload_session
                       SET state = 'rejected', finalize_idempotency_key = %s, failure_code = %s,
                           finalized_at = now(), updated_at = now()
                       WHERE upload_id = %s""",
                    (idempotency_key, "sha256_mismatch", upload_id),
                )
                return {"uploadId": upload_id, "state": "rejected", "reason": "sha256_mismatch", "replayed": False}
            if not isinstance(object_version, str) or not object_version or len(object_version) > 512:
                cur.execute(
                    """UPDATE fluxhub_upload_session
                       SET state = 'rejected', finalize_idempotency_key = %s, failure_code = %s,
                           finalized_at = now(), updated_at = now()
                       WHERE upload_id = %s""",
                    (idempotency_key, "object_version_missing", upload_id),
                )
                return {"uploadId": upload_id, "state": "rejected", "reason": "object_version_missing", "replayed": False}
            if not isinstance(detected_mime, str) or not _MIME.fullmatch(detected_mime.strip()):
                cur.execute(
                    """UPDATE fluxhub_upload_session
                       SET state = 'rejected', finalize_idempotency_key = %s, failure_code = %s,
                           finalized_at = now(), updated_at = now()
                       WHERE upload_id = %s""",
                    (idempotency_key, "mime_detection_failed", upload_id),
                )
                return {"uploadId": upload_id, "state": "rejected", "reason": "mime_detection_failed", "replayed": False}

            content_id = str(uuid.uuid4())
            media_type = _mime_media_type(detected_mime)
            if immediate is not None:
                from .public_media_policy import MEDIA
                from .direct_publication import promote_direct
                def reject(reason):
                    cur.execute("""UPDATE fluxhub_upload_session SET state='rejected',
                        finalize_idempotency_key=%s, failure_code=%s, finalized_at=now(),
                        updated_at=now() WHERE upload_id=%s""", (idempotency_key, reason, upload_id))
                    return {"uploadId": upload_id, "state": "rejected", "reason": reason,
                            "publicationState": "removed", "replayed": False}
                if (visibility != ("private" if profile_avatar else "public") or actual_size > min(self.max_size_bytes, processing_limit()) or
                        detected_mime.lower() not in MEDIA or media_type not in {"image","video","audio"}):
                    return reject("unsupported_public_media")
                if detected_mime.lower() != ("audio/mpeg" if declared_mime == "audio/mp3" else declared_mime):
                    return reject("declared_media_mismatch")
                if attestation is not True or repository is None:
                    return reject("rights_attestation_required")
                # Check the separate metadata capacity before writing the immutable video.
                if custom_thumbnail is not None:
                    from .custom_video_thumbnail import reserve_capacity
                    reserve_capacity(cur, creator_id, custom_thumbnail)
                if automatic_thumbnail is not None and media_type == "video":
                    from .custom_video_thumbnail import validate_shape, reserve_capacity
                    try:
                        validate_shape(automatic_thumbnail, declared_mime)
                        reserve_capacity(cur, creator_id, automatic_thumbnail)
                    except ValueError:
                        # Automatic artwork is best-effort. A full poster ledger
                        # cannot block user media publication; explicit custom
                        # covers retain their existing request semantics.
                        pass
                    else:
                        custom_thumbnail = automatic_thumbnail
                if profile_avatar:
                    verify_avatar = getattr(self.storage, "verify_profile_avatar", None)
                    if not callable(verify_avatar):
                        raise UploadStorageUnavailable("profile photo verification unavailable")
                    try:
                        valid_avatar = verify_avatar(object_key, actual_hash.lower(), actual_size, object_version)
                    except Exception:
                        raise UploadStorageUnavailable("profile photo verification unavailable") from None
                    if valid_avatar is not True:
                        return reject("invalid_profile_photo")
                try:
                    immutable, version = promote_direct(
                        self.storage, object_key, content_id, actual_hash.lower(),
                        object_version, detected_mime.lower(), actual_size)
                except Exception:
                    raise UploadStorageUnavailable("Immutable media origin unavailable") from None
                cur.execute("""INSERT INTO content_item
                    (content_id,creator_account_id,source_type,media_type,mime_type,title,
                     visibility,publication_state,rights_state,moderation_state,safety_state,
                     availability_state,duration_ms)
                    VALUES (%s,%s,'catalogue_asset',%s,%s,%s,%s,'draft',
                            'pending','pending','unscanned','available',0)""",
                    (content_id,creator_id,media_type,detected_mime.lower(),display_name,visibility))
                if video_hints and media_type == "video":
                    cur.execute("UPDATE content_item SET duration_ms=%s,is_short=%s WHERE content_id=%s",
                                (*video_hints, content_id))
                if custom_thumbnail is not None:
                    from .custom_video_thumbnail import store
                    store(cur, content_id, creator_id, custom_thumbnail)
                cur.execute("""UPDATE fluxhub_upload_session SET state='verified',
                    expected_sha256=%s, verified_sha256=%s, detected_mime_type=%s,
                    actual_size_bytes=%s, object_version=%s, storage_object_key=%s,
                    content_id=%s, finalize_idempotency_key=%s, finalized_at=now(),
                    updated_at=now() WHERE upload_id=%s""",
                    (sha256,actual_hash.lower(),detected_mime.lower(),actual_size,version,
                     immutable,content_id,idempotency_key,upload_id))
                from .storage_location_service import register_verified_upload_origin
                register_verified_upload_origin(self.connection,upload_id,content_id,immutable,actual_hash.lower(),
                                                allow_unscanned=True)
                from .public_media_policy import STATEMENT, AVATAR_STATEMENT
                declaration = repository.submit_asset_rights_declaration(
                    creator_id,content_id,idempotency_key="self:" + upload_id,
                    rights_basis="authorized",statement_version=AVATAR_STATEMENT if profile_avatar else STATEMENT,attested=True)
                # Explicit product policy, not a fabricated human review.
                cur.execute("""UPDATE content_asset_rights_declaration
                    SET review_state='self_attested'
                    WHERE declaration_id=%s AND review_state='pending'""",
                    (declaration["declarationId"],))
                if cur.rowcount != 1:
                    raise RuntimeError("self-attestation state changed")
                cur.execute("""UPDATE content_item SET rights_state='cleared',
                    moderation_state='approved',updated_at=now()
                    WHERE content_id=%s AND publication_state='draft' AND safety_state='unscanned'""",
                    (content_id,))
                if post_job is not None:
                    cur.execute("""UPDATE content_item SET post_job=%s, visibility='private', is_short=false
                                   WHERE content_id=%s AND publication_state='draft'""", (post_job,content_id))
                    if cur.rowcount != 1:
                        raise RuntimeError("post attachment staging failed")
                    return {"uploadId":upload_id, "state":"verified", "contentId":content_id,
                            "publicationState":"draft", "replayed":False}
                current = repository.get_catalogue_asset_status(creator_id,content_id)
                if current["publicationState"] != "published":
                    repository.publish_catalogue_asset(creator_id,content_id,
                        idempotency_key="instant:" + upload_id, allow_unscanned=True)
                    current = repository.get_catalogue_asset_status(creator_id,content_id)
                # The client can still write its staging URL until expiry. Never
                # delete/reuse that key here; only the immutable copy is served.
                return {"uploadId":upload_id,"state":"verified",**current,"replayed":False}
            cur.execute(
                """INSERT INTO content_item
                   (content_id, creator_account_id, source_type, media_type, mime_type,
                    title, visibility, publication_state, rights_state, moderation_state,
                    safety_state, availability_state)
                   VALUES (%s,%s,'catalogue_asset',%s,%s,%s,%s,'draft','pending',
                           'pending','pending','available')""",
                (content_id, creator_id, media_type, detected_mime.strip().lower(),
                 display_name, visibility),
            )
            for event_type in ("scan_file", "extract_metadata"):
                cur.execute(
                    """INSERT INTO fluxhub_upload_outbox
                       (outbox_id, upload_id, content_id, event_type, payload, available_at)
                       VALUES (%s,%s,%s,%s,%s::jsonb, now() + interval '3605 seconds')
                       ON CONFLICT (upload_id, event_type) DO NOTHING""",
                    (str(uuid.uuid4()), upload_id, content_id, event_type,
                     json.dumps({"sha256": actual_hash.lower(), "mimeType": detected_mime.lower(),
                                 "storageProvider": row_provider, "objectKey": object_key,
                                 "objectVersion": object_version})),
                )
            cur.execute(
                """UPDATE fluxhub_upload_session
                   SET state = 'verified', expected_sha256 = %s, verified_sha256 = %s,
                       detected_mime_type = %s, actual_size_bytes = %s, object_version = %s,
                       content_id = %s, finalize_idempotency_key = %s,
                       finalized_at = now(), updated_at = now()
                   WHERE upload_id = %s""",
                (sha256, actual_hash.lower(), detected_mime.strip().lower(), actual_size,
                 object_version, content_id, idempotency_key, upload_id),
            )
        return {
            "uploadId": upload_id,
            "state": "verified",
            "contentId": content_id,
            "mediaType": media_type,
            "detectedMimeType": detected_mime.strip().lower(),
            "actualSizeBytes": actual_size,
            "sha256": actual_hash.lower(),
            "safetyState": "pending",
            "rightsState": "pending",
            "moderationState": "pending",
            "publicationState": "draft",
            "replayed": False,
        }
