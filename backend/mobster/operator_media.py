"""Internal entitlement and quota admission for first-party reported media.

No provider call, arbitrary URL, external extraction, or media grant from
a consumer token. This foundation is not an HTTP surface. Future adapters must
bind issue to one-use operator step-up and reserve to an exact signed range,
commit reservations before provider I/O, and revalidate before returning bytes.
"""
from __future__ import annotations
from dataclasses import dataclass,field
import hashlib
from datetime import datetime, timezone
from threading import BoundedSemaphore
import json
import os
import re
import uuid
from .operator_cases import CaseConflict,CaseUnavailable,_lock_case,revision
from .private_media_gateway import protected_author
from .public_media_policy import MEDIA,AUDIO,VIDEO
from .resource_budget import charge,limit

MAX_RANGE=2*1024**2
MAX_GRANT=64*1024**2
GRANT_SECONDS=240
RANGE_SLOTS=BoundedSemaphore(2)
RESOURCES=('operator_review_provider_read','operator_review_egress','operator_review_origin_operations')


def configured():
    return os.getenv('MOBSTER_OPERATOR_MEDIA_REVIEW_READY','false').lower()=='true' and all(limit(x)>0 for x in RESOURCES)


def issue_input(data):
    if not isinstance(data,dict) or set(data)!={'expectedRevision','purpose'} or data['purpose']!='review_reported_media':
        raise ValueError('invalid media review request')
    return revision(data['expectedRevision'])


def range_input(query):
    if not isinstance(query,str) or len(query)>100:raise ValueError('invalid media range')
    match=re.fullmatch(r'grant=([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})&first=(0|[1-9][0-9]{0,10})&last=(0|[1-9][0-9]{0,10})',query)
    if not match:raise ValueError('canonical media range required')
    first,last=int(match.group(2)),int(match.group(3))
    if not 0<=first<=last or last-first+1>MAX_RANGE:raise ValueError('bounded media range required')
    return uuid.UUID(match.group(1)),first,last


@dataclass(frozen=True)
class Snapshot:
    content_id:uuid.UUID
    media_type:str
    mime_type:str
    size:int
    sha256:str=field(repr=False)
    storage_key:str=field(repr=False)
    version:str=field(repr=False)
    declaration_id:uuid.UUID
    assessment_id:uuid.UUID

    @property
    def digest(self):
        values=[str(self.content_id),self.media_type,self.mime_type,self.size,self.sha256,self.storage_key,
                self.version,str(self.declaration_id),str(self.assessment_id)]
        return hashlib.sha256(b'Mobster operator media snapshot v1\0'+json.dumps(values,separators=(',',':')).encode()).digest()


@dataclass(frozen=True)
class ReadTicket:
    grant_id:uuid.UUID
    case_id:uuid.UUID
    revision:int
    snapshot:Snapshot=field(repr=False)
    first:int
    last:int
    request_id:uuid.UUID=field(default_factory=uuid.uuid4)
    @property
    def length(self):return self.last-self.first+1


def snapshot(cur,case):
    # Narrow initial scope: direct, verified, independently rights-cleared
    # Mobster public catalogue assets; no external provider or private media.
    if (case.comment_id is not None or case.source_type!='catalogue_asset' or
        case.media_type not in ('image','audio','video') or case.publication_state!='published' or
        case.moderation_state not in ('approved','limited') or case.safety_state!='clean' or
        case.rights_state!='cleared' or case.availability_state!='available'):
        raise CaseConflict('verified public media unavailable')
    if protected_author(cur,case.subject):raise CaseConflict('private or changing audience')
    cur.execute("""SELECT ci.media_type,ci.mime_type,u.actual_size_bytes,u.verified_sha256,
      u.storage_object_key,u.object_version,d.declaration_id,s.assessment_id
      FROM content_item ci JOIN fluxhub_account a ON a.account_id=ci.creator_account_id AND a.account_status='active'
      JOIN fluxhub_upload_session u ON u.content_id=ci.content_id AND u.creator_account_id=ci.creator_account_id
      JOIN LATERAL (SELECT * FROM content_asset_rights_declaration x WHERE x.content_id=ci.content_id
         ORDER BY x.declaration_version DESC LIMIT 1) d ON d.creator_account_id=ci.creator_account_id
      JOIN LATERAL (SELECT assessment_id,verdict FROM content_safety_assessment x
         WHERE x.content_id=ci.content_id AND x.sha256=u.verified_sha256
         ORDER BY x.scanned_at DESC,x.assessment_id DESC LIMIT 1) s ON s.verdict='clean'
      WHERE ci.content_id=%s AND ci.creator_account_id=%s AND ci.source_type='catalogue_asset'
        AND ci.visibility='public' AND ci.deleted_at IS NULL AND ci.post_job IS NULL
        AND ci.publication_state='published' AND ci.moderation_state IN ('approved','limited')
        AND ci.safety_state='clean' AND ci.rights_state='cleared' AND ci.availability_state='available'
        AND u.storage_provider='neon_object_storage' AND u.state='verified' AND u.visibility='public'
        AND u.verified_sha256 IS NOT NULL AND u.detected_mime_type=ci.mime_type
        AND d.review_state='accepted' AND d.attested AND d.rights_basis IN ('owns','authorized','licensed','permission')
        AND d.reviewer_account_id IS NOT NULL AND d.reviewer_account_id<>d.creator_account_id""",(case.content_id,case.subject))
    row=cur.fetchone()
    if row is None:raise CaseConflict('verified public media unavailable')
    kind,mime,size,digest,key,version,declaration,assessment=row
    allowed={'image':MEDIA-AUDIO-VIDEO,'audio':AUDIO,'video':VIDEO}
    if (kind!=case.media_type or mime not in allowed.get(kind,set()) or type(size)is not int
        or not 0<size<=10*1024**3 or not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest)
        or key!='private/fluxhub/immutable/'+str(case.content_id)+'/'+digest
        or not isinstance(version,str) or len(version)>512 or not version.startswith('sha256:'+digest+':')):
        raise CaseConflict('immutable media identity unavailable')
    parts=version.split(':',3)
    if len(parts)!=4 or not re.fullmatch(r'[A-Fa-f0-9]{32}(?:-[0-9]+)?',parts[2]) or not parts[3]:
        raise CaseConflict('immutable provider version unavailable')
    return Snapshot(case.content_id,kind,mime,size,digest,key,version,declaration,assessment)


def issue(db,admission,case_id,expected):
    if not configured():raise CaseUnavailable('media review unavailable')
    grant=uuid.uuid4()
    with db.cursor() as cur:
        case=_lock_case(cur,admission,case_id,expected)
        if case.report_state!='pending':raise CaseConflict('report already resolved')
        verified=snapshot(cur,case)
        cur.execute("""UPDATE mobster_operator_media_grant SET revoked_at=clock_timestamp()
           WHERE session_id=%s AND case_id=%s AND revoked_at IS NULL""",(admission.session_id,case_id))
        cur.execute("""INSERT INTO mobster_operator_media_grant(grant_id,case_id,session_id,revision,content_id,snapshot_digest,
              created_at,expires_at) VALUES (%s,%s,%s,%s,%s,%s,statement_timestamp(),statement_timestamp()+interval '4 minutes')""",
           (grant,case_id,admission.session_id,expected,verified.content_id,verified.digest))
    # This is not evidence viewed or an authorization to export/download.
    return {'grantId':str(grant),'caseId':str(case_id),'revision':expected,'kind':verified.media_type,
        'mimeType':verified.mime_type,'sizeBytes':verified.size,'maxRangeBytes':MAX_RANGE,
        'grantByteLimit':MAX_GRANT,'expiresInSeconds':GRANT_SECONDS}


def _grant(cur,admission,case_id,grant,lock=False):
    # Caller must have current independently signed operator admission.
    cur.execute("""SELECT revision,content_id,snapshot_digest,reserved_bytes
      FROM mobster_operator_media_grant WHERE grant_id=%s AND case_id=%s AND session_id=%s
        AND revoked_at IS NULL AND expires_at>clock_timestamp()"""+(" FOR UPDATE" if lock else ""),
        (grant,case_id,admission.session_id))
    row=cur.fetchone()
    if row is None:raise CaseUnavailable('media grant unavailable')
    return row


def reserve(db,admission,case_id,grant,first,last):
    if not configured():raise CaseUnavailable('media review unavailable')
    if type(first)is not int or type(last)is not int or not 0<=first<=last or last-first+1>MAX_RANGE:
        raise ValueError('invalid media range')
    length=last-first+1
    with db.cursor() as cur:
        before=_grant(cur,admission,case_id,grant)
        # Lock case first, grant second, consistent with reissue.
        case=_lock_case(cur,admission,case_id,before[0])
        if case.report_state!='pending':raise CaseConflict('report already resolved')
        verified=snapshot(cur,case)
        latest=_grant(cur,admission,case_id,grant,lock=True)
        if latest[:3]!=before[:3] or latest[1]!=verified.content_id or bytes(latest[2])!=verified.digest or last>=verified.size:
            raise CaseConflict('review media or range changed')
        if latest[3]>MAX_GRANT-length:raise CaseConflict('review grant byte budget exhausted')
        # Transactional reservation, consumed even if the future storage read
        # fails after commit. Never reserve external URLs or retry for free.
        charge(cur,RESOURCES[0],length);charge(cur,RESOURCES[1],length);charge(cur,RESOURCES[2],2)
        cur.execute("""UPDATE mobster_operator_media_grant SET reserved_bytes=reserved_bytes+%s
             WHERE grant_id=%s AND revoked_at IS NULL AND expires_at>clock_timestamp()
             AND reserved_bytes<=67108864-%s RETURNING grant_id""",(length,grant,length))
        if cur.fetchone() is None:raise CaseConflict('review grant changed')
    return ReadTicket(grant,case_id,before[0],verified,first,last)


def revalidate(db,sessions,admission,ticket):
    """Before returning provider bytes, recheck current session and exact case/media."""
    if not configured():return False
    authority=sessions._locked_authority(db)
    if authority is None or (authority.account_id,authority.generation,authority.device_id,authority.factor_id)!=(
        admission.account_id,admission.generation,admission.device_id,admission.factor_id):
        return False
    try:
        with db.cursor() as cur:
            current=sessions._session(cur,authority,admission.access_digest,'request')
            if current is None or current[0]!=admission.session_id:return False
            case=_lock_case(cur,admission,ticket.case_id,ticket.revision)
            if case.report_state!='pending':return False
            verified=snapshot(cur,case)
            granted=_grant(cur,admission,ticket.case_id,ticket.grant_id,lock=True)
            return (granted[0]==ticket.revision and granted[1]==verified.content_id and
                    bytes(granted[2])==verified.digest==ticket.snapshot.digest)
    except (CaseConflict,CaseUnavailable):return False


def eligible_storage(storage):
    from .neon_object_storage import NeonObjectStorage
    return type(storage) is NeonObjectStorage and storage.review_only is True


def fetch_chunk(storage,ticket):
    """Read only the immutable first-party range. No database connection here.

    The caller has already committed quota. The dedicated review-only adapter
    disables automatic ordinary request retries; no redirect or caller URL
    is used. Metadata is checked against the grant and exact Content-Range.
    A failure spends the reservation and returns no bytes to the client.
    """
    if not configured() or not eligible_storage(storage):
        raise CaseUnavailable('review storage unavailable')
    source=ticket.snapshot
    if ticket.length>MAX_RANGE or not 0<=ticket.first<=ticket.last<source.size:
        raise CaseConflict('bounded media range required')
    if storage.get_object_version(source.storage_key,source.sha256)!=source.version:
        raise CaseConflict('review object changed')
    parts=source.version.split(':',3)
    result=storage.client.get_object(Bucket=storage.bucket,Key=source.storage_key,
        IfMatch='"'+parts[2]+'"',Range=f'bytes={ticket.first}-{ticket.last}')
    body=result.get('Body')
    if body is None:raise CaseUnavailable('review object unavailable')
    try:
        modified=result.get('LastModified')
        modified_text=modified.astimezone(timezone.utc).isoformat() if isinstance(modified,datetime) else str(modified or '')
        etag=str(result.get('ETag','')).strip('"')
        if (result.get('ResponseMetadata',{}).get('HTTPStatusCode')!=206 or
            type(result.get('ContentLength')) is not int or result['ContentLength']!=ticket.length or
            result.get('ContentRange')!=f'bytes {ticket.first}-{ticket.last}/{source.size}' or
            etag!=parts[2] or modified_text!=parts[3]):
            raise CaseConflict('review object or range changed')
        chunks=bytearray()
        while len(chunks)<ticket.length:
            data=body.read(min(65536,ticket.length-len(chunks)))
            if not isinstance(data,bytes) or not data or len(data)>ticket.length-len(chunks):
                raise CaseUnavailable('incomplete review range')
            chunks.extend(data)
        if body.read(1)!=b'':
            raise CaseUnavailable('unexpected review range length')
        return bytes(chunks)
    finally:
        body.close()


def mark_ready(db,admission,ticket):
    """Called only after successful provider read and in the revalidation/audit transaction.

    Byte readiness is not receipt, playback, or an operator decision. A random
    range correlation ID in the prepared response binds a later explicit
    acknowledgement. Duplicate readiness audit causes the transaction to roll back.
    """
    with db.cursor() as cur:
        cur.execute("""UPDATE mobster_operator_media_grant SET prepared_bytes=prepared_bytes+%s,last_ready_range_id=%s
            WHERE grant_id=%s AND session_id=%s AND case_id=%s AND revision=%s AND snapshot_digest=%s
              AND revoked_at IS NULL AND expires_at>clock_timestamp()
              AND prepared_bytes<=reserved_bytes-%s RETURNING grant_id""",
            (ticket.length,ticket.request_id,ticket.grant_id,admission.session_id,ticket.case_id,ticket.revision,
             ticket.snapshot.digest,ticket.length))
        if cur.fetchone()!=(ticket.grant_id,):
            raise CaseConflict('review readiness changed')


def confirm_input(data):
    if not isinstance(data,dict) or set(data)!={'expectedRevision','grantId','rangeId','purpose'} or data['purpose']!='confirm_reviewed_media':
        raise ValueError('invalid media confirmation')
    ids=[]
    for name in ('grantId','rangeId'):
        value=data[name]
        if not isinstance(value,str) or not re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}',value):
            raise ValueError('invalid review identity')
        ids.append(uuid.UUID(value))
    return revision(data['expectedRevision']),*ids


def confirm(db,admission,case_id,expected,grant_id,range_id):
    """Explicit operator acknowledgement of a specific bounded prepared range.

    Called only by a separately signed, exact one-use step-up. This establishes
    a review record, not proof of full-media playback or infringement.
    """
    if not configured():raise CaseUnavailable('media review unavailable')
    with db.cursor() as cur:
        case=_lock_case(cur,admission,case_id,expected)
        if case.report_state!='pending':raise CaseConflict('report already resolved')
        verified=snapshot(cur,case)
        cur.execute("""SELECT snapshot_digest,prepared_bytes FROM mobster_operator_media_grant
            WHERE grant_id=%s AND case_id=%s AND session_id=%s AND revision=%s AND content_id=%s
              AND revoked_at IS NULL AND expires_at>clock_timestamp() AND last_ready_range_id=%s
              AND prepared_bytes>0 FOR UPDATE""",
            (grant_id,case_id,admission.session_id,expected,verified.content_id,range_id))
        row=cur.fetchone()
        if row is None or bytes(row[0])!=verified.digest:
            raise CaseConflict('current prepared review range required')
        cur.execute("""INSERT INTO mobster_operator_media_review(case_id,session_id,revision,grant_id,range_id,
                snapshot_digest,prepared_bytes,confirmed_at,expires_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,statement_timestamp(),statement_timestamp()+interval '5 minutes')
            ON CONFLICT(case_id,session_id,revision) DO UPDATE SET grant_id=excluded.grant_id,range_id=excluded.range_id,
                snapshot_digest=excluded.snapshot_digest,prepared_bytes=excluded.prepared_bytes,
                confirmed_at=excluded.confirmed_at,expires_at=excluded.expires_at
            WHERE mobster_operator_media_review.range_id<>excluded.range_id RETURNING case_id""",
            (case_id,admission.session_id,expected,grant_id,range_id,verified.digest,row[1]))
        if cur.fetchone()!=(case_id,):
            raise CaseConflict('review range already confirmed')
    return {'caseId':str(case_id),'revision':expected,'grantId':str(grant_id),'rangeId':str(range_id),
            'kind':'reported_public_media','preparedBytes':row[1],'reviewValidForSeconds':300}


def reviewed_digest(cur,case,admission):
    if not configured():raise CaseConflict('media review unavailable')
    verified=snapshot(cur,case)
    cur.execute("""SELECT 1 FROM mobster_operator_media_review r JOIN mobster_operator_media_grant g ON g.grant_id=r.grant_id
        WHERE r.case_id=%s AND r.session_id=%s AND r.revision=%s AND r.snapshot_digest=%s
          AND r.expires_at>clock_timestamp() AND r.prepared_bytes>0
          AND g.case_id=r.case_id AND g.session_id=r.session_id AND g.revision=r.revision
          AND g.snapshot_digest=r.snapshot_digest AND g.revoked_at IS NULL""",
        (case.case_id,admission.session_id,case.revision,verified.digest))
    if cur.fetchone() is None:raise CaseConflict('fresh confirmed media evidence required')
    return verified.digest
