"""Expiring, operator-only bridge to a separately trusted scan runtime.

The API retains private DB/S3 credentials and all state transitions. The
operator receives only a short-lived GET for the exact immutable job object,
then reports independently observed SHA-256-bound scanner/metadata evidence.
No regular account or client can authorize this interface.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit

from .upload_outbox_worker import UploadOutboxWorker, InvalidScanEvidence
from .storage_lifecycle import staging_keys

LOG = logging.getLogger(__name__)
PREFIX = "/internal/upload-worker/"
MAX_BYTES = 64 * 1024 * 1024  # bounded operator batches on the free API
MAX_BODY = 32 * 1024
SHA = re.compile(r"^[a-f0-9]{64}$")


def _uuid(value):
    return str(uuid.UUID(str(value)))


def _parse_expiry(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result.astimezone(timezone.utc) if result.tzinfo else None
    except (ValueError, AttributeError, TypeError):
        return None


def _job(connection, upload_id=None, kind=None, claim=None):
    availability = """AND o.attempts<8 AND o.available_at<=now()
              AND (o.state IN ('pending','failed') OR
                   (o.state='processing' AND (o.lease_until IS NULL OR o.lease_until<=clock_timestamp())))"""
    claim_params = ()
    if claim is not None:
        availability = """AND o.outbox_id=%s::uuid AND o.state='processing'
                 AND o.lease_owner=%s AND o.attempts=%s AND o.lease_until>clock_timestamp()"""
        claim_params = (claim[0], claim[1], claim[2])
    params = (*claim_params, MAX_BYTES, upload_id, upload_id, kind, kind)
    with connection.cursor() as cur:
        cur.execute("""SELECT o.upload_id, o.content_id, o.event_type, o.payload,
                   u.storage_object_key,u.object_version,u.verified_sha256,
                   u.actual_size_bytes,u.detected_mime_type,c.creator_account_id, o.outbox_id, o.attempts
            FROM fluxhub_upload_outbox o
            JOIN fluxhub_upload_session u ON u.upload_id=o.upload_id AND u.content_id=o.content_id
            JOIN content_item c ON c.content_id=o.content_id AND c.creator_account_id=u.creator_account_id
            WHERE o.event_type IN ('scan_file','extract_metadata')
              """ + availability + """
              AND u.state='verified'  AND u.storage_provider='neon_object_storage'
              AND u.actual_size_bytes BETWEEN 1 AND %s AND c.deleted_at IS NULL
              AND c.publication_state='draft' AND c.source_type='catalogue_asset'
              AND ((o.event_type='scan_file' AND c.safety_state IN ('pending','stale')) OR
                   (o.event_type='extract_metadata' AND c.safety_state='clean'
                    AND EXISTS (SELECT 1 FROM fluxhub_upload_outbox s WHERE s.upload_id=o.upload_id
                                AND s.event_type='scan_file' AND s.state='completed')))
              AND (%s::uuid IS NULL OR o.upload_id=%s::uuid)
              AND (%s::text IS NULL OR o.event_type=%s)
            ORDER BY (o.event_type='extract_metadata'),o.available_at,o.created_at,o.outbox_id LIMIT 1""", params)
        row = cur.fetchone()
    if not row:
        return None
    upload, content, event, payload, key, version, digest, size, mime, owner, outbox, attempts = row
    upload, content, owner = map(_uuid, (upload, content, owner))
    immutable = f"private/fluxhub/immutable/{content}/{digest}"
    if (not isinstance(digest, str) or not SHA.fullmatch(digest)
            or not isinstance(version, str) or not version.startswith("sha256:" + digest + ":")
            or not isinstance(payload, dict) or payload.get("objectKey") != key
            or payload.get("objectVersion") != version or payload.get("sha256") != digest
            or (event == "scan_file" and key not in staging_keys(owner, upload))
            or (event == "extract_metadata" and key != immutable)):
        raise InvalidScanEvidence("remote_job_reference_invalid")
    return dict(uploadId=upload, contentId=content, event=event, key=key, version=version,
                sha256=digest, sizeBytes=int(size), mimeType=mime or "application/octet-stream",
                immutable=immutable, outboxId=_uuid(outbox), attempts=int(attempts), payload=payload)


class PinnedPromotion:
    """Reuse the same immutable bytes actually inspected by the remote scanner."""
    def __init__(self, storage, job, promoted_version):
        self.storage, self.job, self.promoted_version = storage, job, promoted_version

    def __getattr__(self, name):
        return getattr(self.storage, name)

    def promote_object(self, source_key, content_id, sha256, expected_object_version):
        job = self.job
        if (source_key, str(content_id), sha256, expected_object_version) != (
                job["key"], job["contentId"], job["sha256"], job["version"]):
            raise InvalidScanEvidence("remote_promotion_scope_changed")
        if (self.storage.get_object_version(source_key, sha256) != expected_object_version
                or self.storage.get_object_version(job["immutable"], sha256) != self.promoted_version):
            raise InvalidScanEvidence("remote_scanned_version_changed")
        return job["immutable"], self.promoted_version


class BoundScanner:
    def __init__(self, job, evidence):
        self.job, self.evidence = job, evidence

    def scan(self, *, storage, object_key, expected_sha256):
        if (object_key, expected_sha256) != (self.job["immutable"], self.job["sha256"]):
            raise InvalidScanEvidence("remote_scan_scope_changed")
        return self.evidence


class BoundExtractor:
    def __init__(self, job, evidence):
        self.job, self.evidence = job, evidence

    def extract(self, *, storage, object_key, expected_sha256, mime_type=None):
        if (object_key, expected_sha256) != (self.job["immutable"], self.job["sha256"]):
            raise InvalidScanEvidence("remote_metadata_scope_changed")
        return self.evidence


class RemoteUploadWorker:
    def __init__(self, connect, storage, *, env=None):
        self.connect, self.storage = connect, storage
        self.env = os.environ if env is None else env

    def _authorized(self, environ):
        token = self.env.get("MOBSTER_REMOTE_UPLOAD_WORKER_TOKEN", "")
        deadline = _parse_expiry(self.env.get("MOBSTER_REMOTE_UPLOAD_WORKER_EXPIRES_AT", ""))
        supplied = environ.get("HTTP_AUTHORIZATION", "")
        return bool(self.storage is not None and SHA.fullmatch(token) and deadline
                    and datetime.now(timezone.utc) < deadline and isinstance(supplied, str)
                    and supplied.isascii() and hmac.compare_digest(supplied, "Bearer " + token))

    @staticmethod
    def _response(start_response, status, data):
        raw = json.dumps(data, separators=(",", ":")).encode()
        start_response(status, [("Content-Type", "application/json"), ("Cache-Control", "no-store"),
                                ("Content-Length", str(len(raw)))])
        return [raw]

    def _ticket(self, job, worker_id, promoted):
        record = {k: job[k] for k in ("outboxId","uploadId","event","attempts","sha256","version")}
        record.update(worker=worker_id, promotedVersion=promoted)
        raw = base64.urlsafe_b64encode(json.dumps(record, sort_keys=True, separators=(",", ":")).encode()).decode()
        mac = hmac.new(self.env["MOBSTER_REMOTE_UPLOAD_WORKER_TOKEN"].encode(),raw.encode(),hashlib.sha256).hexdigest()
        return raw + "." + mac

    def _decode_ticket(self, ticket):
        if not isinstance(ticket, str) or len(ticket)>4096:
            raise ValueError("invalid ticket")
        raw, mac = ticket.split(".",1)
        expected = hmac.new(self.env["MOBSTER_REMOTE_UPLOAD_WORKER_TOKEN"].encode(),raw.encode(),hashlib.sha256).hexdigest()
        if not hmac.compare_digest(mac, expected):
            raise ValueError("invalid ticket")
        record = json.loads(base64.urlsafe_b64decode(raw))
        return record

    def _next(self):
        with self.connect() as db:
            job = _job(db)
        if not job:
            return {"job": None}
        worker = UploadOutboxWorker(self.connect, self.storage, lease_seconds=900,
                                    only_upload_id=job["uploadId"])
        with self.connect() as db:
            row = worker._claim(db, event_type=job["event"])
        if not row:
            return {"job": None}
        claim = (_uuid(row[0]), worker.worker_id, int(row[4]))
        try:
            with self.connect() as db:
                job = _job(db, job["uploadId"],job["event"],claim=claim)
            if not job:
                raise InvalidScanEvidence("remote_claim_scope_changed")
            with worker._keep_claim(row):
                if job["event"] == "scan_file":
                    key, version = self.storage.promote_object(job["key"],job["contentId"],
                                                               job["sha256"],job["version"])
                    if key != job["immutable"]:
                        raise InvalidScanEvidence("remote_promotion_scope_changed")
                else:
                    version = self.storage.get_object_version(job["immutable"],job["sha256"])
                    if version != job["version"]:
                        raise InvalidScanEvidence("remote_metadata_version_changed")
                if not isinstance(version, str) or not version.startswith("sha256:" + job["sha256"] + ":"):
                    raise InvalidScanEvidence("remote_promotion_version_invalid")
                url, lifetime = self.storage.create_download_url(job["immutable"],"scan.bin",
                                                                 job["mimeType"],expires_in=900)
                parsed = urlsplit(url)
                if parsed.scheme != "https" or not parsed.hostname or not parsed.hostname.endswith(".neon.tech"):
                    raise InvalidScanEvidence("remote_storage_origin_invalid")
            return {"job": {k: job[k] for k in ("event","sha256","sizeBytes","mimeType")}
                    | {"ticket":self._ticket(job, worker.worker_id, version),
                       "downloadUrl": url, "expiresInSeconds": lifetime}}
        except Exception:
            # The same lease/attempt must own any defer. Leave all files unpublished.
            with self.connect() as db:
                worker._defer(db,row,"remote_preparation_error")
            raise

    def _complete(self, body):
        if not isinstance(body,dict) or not set(body)<={"ticket","scan","metadata"}:
            raise ValueError("invalid operation")
        record = self._decode_ticket(body.get("ticket"))
        upload,event = _uuid(record["uploadId"]),record["event"]
        if event not in {"scan_file","extract_metadata"}:
            raise ValueError("invalid event")
        claim = (_uuid(record["outboxId"]),_uuid(record["worker"]),int(record["attempts"]))
        with self.connect() as db:
            job = _job(db,upload,event,claim=claim)
        if not job:
            return {"state":"not_claimable"}
        promoted = record["promotedVersion"]
        if (record.get("sha256"),record.get("version")) != (job["sha256"],job["version"]):
            raise InvalidScanEvidence("remote_job_reference_changed")
        if self.storage.get_object_version(job["immutable"],job["sha256"]) != promoted:
            raise InvalidScanEvidence("remote_scanned_version_changed")
        scanner = None
        extractor = None
        if event == "scan_file":
            if "metadata" in body:
                raise ValueError("scan result only")
            evidence = body.get("scan")
            UploadOutboxWorker._validate_evidence(evidence,job["sha256"])
            if (evidence.get("scannerName") != "ClamAV"
                    or not re.match(r"^ClamAV [^/]+/[0-9]+/", evidence.get("scannerVersion", ""))
                    or evidence.get("verdict") not in {"clean","malicious"}):
                raise InvalidScanEvidence("remote_scanner_evidence_invalid")
            if self.storage.get_object_version(job["key"],job["sha256"]) != job["version"]:
                raise InvalidScanEvidence("remote_staging_version_changed")
            scanner = BoundScanner(job,evidence)
        else:
            if "scan" in body or promoted != job["version"]:
                raise InvalidScanEvidence("remote_metadata_evidence_invalid")
            evidence = body.get("metadata")
            UploadOutboxWorker._validate_metadata_result(evidence,job["sha256"])
            extractor = BoundExtractor(job,evidence)
        worker = UploadOutboxWorker(self.connect,PinnedPromotion(self.storage,job,promoted),
                                    scanner=scanner,metadata_extractor=extractor,
                                    lease_seconds=900,worker_id=claim[1],only_upload_id=upload)
        row = (job["outboxId"],job["uploadId"],job["contentId"],job["payload"],job["attempts"])
        if event == "extract_metadata":
            return {"metadata":worker.process_metadata_one(claimed_job=row)}
        return {"scan":worker.process_one(claimed_job=row)}

    def wrap(self, app):
        def handler(environ, start_response):
            path = environ.get("PATH_INFO", "")
            if path not in {PREFIX + "next", PREFIX + "complete"}:
                return app(environ, start_response)
            if not self._authorized(environ):
                return self._response(start_response, "404 Not Found", {"error": "not_found"})
            if environ.get("REQUEST_METHOD") != "POST":
                return self._response(start_response, "405 Method Not Allowed", {"error": "method_not_allowed"})
            try:
                size = int(environ.get("CONTENT_LENGTH", "0"))
                if not 0 < size <= MAX_BODY:
                    raise ValueError("invalid request size")
                body = json.loads(environ["wsgi.input"].read(size))
                if path.endswith("/next") and body != {}:
                    raise ValueError("invalid request")
                result = self._next() if path.endswith("/next") else self._complete(body)
                return self._response(start_response, "200 OK", result)
            except (ValueError, InvalidScanEvidence, TypeError, KeyError):
                return self._response(start_response, "409 Conflict", {"error": "invalid_or_changed_job"})
            except Exception as error:
                LOG.warning("Remote upload-worker request failed (%s)", type(error).__name__)
                return self._response(start_response, "503 Service Unavailable", {"error": "worker_unavailable"})
        return handler
