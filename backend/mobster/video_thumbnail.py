"""Generate one bounded poster from a verified immutable platform video.

This is a derivative, not a safety verdict. Never fetch a URL supplied by users.
"""
import hashlib
import re
import subprocess
import tempfile
import time
from pathlib import Path

from .comment_image import normalize_comment_image
from .storage_lifecycle import quota_limits, reserve_capacity
from .public_media_policy import VIDEO

MAX_POSTER_BYTES = 256 * 1024
DEFAULT_SOURCE_LIMIT = 128 * 1024**2
HASH = re.compile(r"[0-9a-f]{64}")
WORKER_LOCK = "mobster:video-poster-worker:v1"

# Source eligibility must agree with the generation and cleanup paths.
SOURCE_GATE = """c.source_type='catalogue_asset' AND c.media_type='video'
              AND c.mime_type IN ({})
              AND c.visibility='public' AND c.publication_state='published'
              AND c.rights_state='cleared' AND c.moderation_state='approved'
              AND c.safety_state IN ('clean','unscanned') AND c.availability_state='available'
              AND c.deleted_at IS NULL AND a.account_status='active'
              AND u.creator_account_id=c.creator_account_id AND u.state='verified'
              AND u.storage_provider='neon_object_storage'
              AND u.storage_object_key='private/fluxhub/immutable/' || c.content_id::text || '/' || u.verified_sha256
              AND u.object_version IS NOT NULL""".format(','.join("'" + mime + "'" for mime in sorted(VIDEO)))


def _worker_lock(cur):
    cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))",(WORKER_LOCK,))
    return cur.fetchone()[0]


def _source_still_eligible(cur, cid, digest, owner):
    cur.execute("""SELECT 1 FROM content_item c JOIN fluxhub_upload_session u ON u.content_id=c.content_id
        JOIN fluxhub_account a ON a.account_id=c.creator_account_id
        WHERE c.content_id=%s AND u.verified_sha256=%s AND c.creator_account_id=%s AND """ + SOURCE_GATE,
        (cid,digest,owner))
    return cur.fetchone() is not None


def poster_key(content_id, source_sha):
    import uuid
    if not isinstance(source_sha,str) or not HASH.fullmatch(source_sha):
        raise ValueError("invalid source digest")
    return "private/mobster/video-posters/" + str(uuid.UUID(str(content_id))) + "/" + source_sha


def extract_poster(source, destination):
    # Restricted local inputs, no audio, one frame, bounded output and runtime.
    for seek in ("1", "0"):
        Path(destination).unlink(missing_ok=True)
        result = subprocess.run(
            ["ffmpeg","-nostdin","-v","error","-y","-protocol_whitelist","file",
             "-max_alloc","67108864","-threads","1","-ss",seek,"-i",str(source),
             "-map","0:V:0","-an","-sn","-dn","-frames:v","1",
             "-vf","scale=640:640:force_original_aspect_ratio=decrease",
             "-filter_threads","1","-threads","1","-q:v","5","-fs",str(MAX_POSTER_BYTES),
             "-f","image2",str(destination)],
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            timeout=35,check=False)
        if result.returncode == 0 and Path(destination).is_file():
            with open(destination,"rb") as stream:
                data = stream.read(MAX_POSTER_BYTES+1)
            if 0 < len(data) <= MAX_POSTER_BYTES:
                clean = normalize_comment_image(data,"image/jpeg")
                if len(clean) <= MAX_POSTER_BYTES:
                    return clean
    raise ValueError("poster extraction unavailable")


def download_bounded(storage, key, destination, size, digest):
    response = storage.client.get_object(Bucket=storage.bucket,Key=key)
    body = response["Body"]
    total = 0
    sha = hashlib.sha256()
    deadline = time.monotonic()+90
    try:
        if response.get("ContentLength") != size:
            raise ValueError("source size changed")
        with open(destination,"wb") as output:
            for chunk in body.iter_chunks(chunk_size=1024**2):
                total += len(chunk)
                if total > size or time.monotonic()>deadline:
                    raise ValueError("source transfer exceeded bound")
                sha.update(chunk)
                output.write(chunk)
        if total != size or sha.hexdigest() != digest:
            raise ValueError("source integrity mismatch")
    finally:
        body.close()


def process_one(connection, storage, *, source_limit=DEFAULT_SOURCE_LIMIT, preferred_asset=None, preferred_owner=None):
    if type(source_limit) is not int or not 1 <= source_limit <= 512*1024**2:
        raise ValueError("invalid poster source limit")
    if getattr(storage,"PROVIDER",None) != "neon_object_storage":
        raise ValueError("configured platform storage required")
    selected = ""
    params = (source_limit,)
    if preferred_asset is not None or preferred_owner is not None:
        import uuid
        preferred_asset = str(uuid.UUID(str(preferred_asset)))
        preferred_owner = str(uuid.UUID(str(preferred_owner)))
        selected = " AND c.content_id=%s AND c.creator_account_id=%s "
        params += (preferred_asset, preferred_owner)
    with connection.cursor() as cur:
        if not _worker_lock(cur):
            return False
        cur.execute("""SELECT c.content_id::text,u.storage_object_key,u.verified_sha256,
                              u.object_version,u.actual_size_bytes,c.creator_account_id::text,
                              t.content_id IS NOT NULL
            FROM content_item c JOIN fluxhub_upload_session u ON u.content_id=c.content_id
            JOIN fluxhub_account a ON a.account_id=c.creator_account_id
            LEFT JOIN mobster_video_thumbnail t ON t.content_id=c.content_id
            WHERE """ + SOURCE_GATE + """
              AND NOT EXISTS (SELECT 1 FROM mobster_custom_video_thumbnail custom WHERE custom.content_id=c.content_id)
              AND u.actual_size_bytes BETWEEN 1 AND %s
              """ + selected + """
              AND (t.content_id IS NULL OR (t.source_sha256=u.verified_sha256 AND t.state='pending'
                    AND t.owner_id=c.creator_account_id AND t.reserved_bytes>0
                    AND t.attempts<3 AND t.next_attempt_at<=now()))
            ORDER BY (t.content_id IS NOT NULL) DESC,c.published_at DESC,c.content_id
            LIMIT 1 FOR UPDATE OF c SKIP LOCKED""",params)
        row = cur.fetchone()
        if not row:
            return False
        cid,key,digest,version,size,owner,existing = row
        if not existing:
            owner_limit,total_limit = quota_limits()
            if not reserve_capacity(cur,owner,MAX_POSTER_BYTES,owner_limit=owner_limit,total_limit=total_limit):
                return False
            cur.execute("""INSERT INTO mobster_video_thumbnail(content_id,source_sha256,owner_id)
                VALUES (%s,%s,%s) ON CONFLICT (content_id) DO NOTHING""",(cid,digest,owner))
    # Commit BEFORE any provider write. A crash cannot lose the charged row.
    connection.commit()
    with connection.cursor() as cur:
        if not _worker_lock(cur):
            return False
        cur.execute("SELECT 1 FROM content_item WHERE content_id=%s FOR UPDATE",(cid,))
        if not cur.fetchone() or not _source_still_eligible(cur,cid,digest,owner):
            return False
        cur.execute("""SELECT 1 FROM fluxhub_upload_session WHERE content_id=%s AND creator_account_id=%s
            AND storage_object_key=%s AND verified_sha256=%s AND object_version=%s
            AND actual_size_bytes=%s AND state='verified' FOR SHARE""",(cid,owner,key,digest,version,size))
        if not cur.fetchone():
            return False
        cur.execute("""UPDATE mobster_video_thumbnail SET attempts=attempts+1,stale_since=NULL
            WHERE content_id=%s AND source_sha256=%s AND owner_id=%s AND state='pending'
              AND reserved_bytes>0 AND attempts<3 AND next_attempt_at<=now() RETURNING attempts""",
            (cid,digest,owner))
        attempt_row=cur.fetchone()
        if not attempt_row:
            return False
        attempt=attempt_row[0]
        try:
            if storage.get_object_version(key,digest)!=version:
                raise ValueError("source changed")
            with tempfile.TemporaryDirectory(prefix="mobster-poster-") as folder:
                source = Path(folder)/"video"
                download_bounded(storage,key,source,int(size),digest)
                data = extract_poster(source,Path(folder)/"poster.jpg")
            fingerprint = hashlib.sha256(data).hexdigest()
            dest = poster_key(cid,digest)
            storage.client.put_object(Bucket=storage.bucket,Key=dest,Body=data,
                ContentType="image/jpeg",CacheControl="private, no-store")
            # Read the small derivative back, bounded by the generated byte count.
            with tempfile.TemporaryDirectory(prefix="mobster-poster-check-") as folder:
                download_bounded(storage,dest,Path(folder)/"poster.jpg",len(data),fingerprint)
            poster_version = storage.get_object_version(dest,fingerprint)
            if storage.get_object_version(key,digest)!=version:
                raise ValueError("source changed")
        except Exception:
            cur.execute("""UPDATE mobster_video_thumbnail SET state=%s,
                next_attempt_at=now()+interval '1 hour' WHERE content_id=%s""",
                ("failed" if attempt>=3 else "pending",cid))
            return True
        cur.execute("""UPDATE mobster_video_thumbnail SET state='ready',
            thumbnail_sha256=%s,object_version=%s,stale_since=NULL WHERE content_id=%s""",
            (fingerprint,poster_version,cid))
        cur.execute("UPDATE content_item SET has_thumbnail=TRUE WHERE content_id=%s",(cid,))
        return True


POSTER_LOOKUP = """SELECT thumbnail_sha256,object_version FROM mobster_video_thumbnail
            WHERE content_id=%s AND source_sha256=%s AND state='ready' AND reserved_bytes>0 AND stale_since IS NULL"""


def resolve_poster(connection, storage, asset_id, source_sha, expires_in):
    with connection.cursor() as cur:
        cur.execute(POSTER_LOOKUP,(asset_id,source_sha))
        row = cur.fetchone()
    return resolve_poster_row(storage, asset_id, source_sha, expires_in, row)


def resolve_poster_row(storage, asset_id, source_sha, expires_in, row):
    """Sign only a ready metadata row selected by the authoritative lookup."""
    if not row:
        return None
    digest,version = row
    key = poster_key(asset_id,source_sha)
    if not isinstance(digest,str) or not HASH.fullmatch(digest):
        return None
    if storage.get_object_version(key,digest)!=version:
        return None
    url,_ = storage.create_media_url(key,"image/jpeg",expires_in=min(expires_in,300))
    return url


def optional_thumbnail_url(connection, delivery, asset_id, feed_item, viewer):
    """A missing or failed derivative must not invalidate original playback."""
    from urllib.parse import urlsplit
    try:
        # A savepoint protects the enclosing grant transaction if the query fails.
        with connection.transaction():
            url = delivery.resolve_published_asset(connection,asset_id,purpose="thumbnail",
                expires_in_seconds=300,feed_item=feed_item,account_id=viewer)
            if not isinstance(url,str) or len(url)>4096:
                return None
            parsed = urlsplit(url)
            if (parsed.scheme!="https" or not parsed.hostname or parsed.username is not None
                    or parsed.password is not None or parsed.fragment or parsed.port not in (None,443)):
                return None
            return url
    except Exception:
        return None


def cleanup_one(connection, storage):
    """Reconcile one stale derivative; never enumerate or delete video originals.

    First observation starts a grace period. Retain failed-job tombstones
    while their source is eligible, so cleanup cannot reset the retry budget.
    A remote failure rolls back the row change and keeps capacity charged.
    """
    if getattr(storage,"PROVIDER",None) != "neon_object_storage":
        raise ValueError("configured platform storage required")
    with connection.cursor() as cur:
        if not _worker_lock(cur):
            return "busy"
        cur.execute("""SELECT t.content_id::text,t.source_sha256,t.owner_id::text,
                              t.state,t.reserved_bytes,t.stale_since
            FROM mobster_video_thumbnail t
            WHERE (t.state='failed' AND t.reserved_bytes>0 OR NOT EXISTS (
                SELECT 1 FROM content_item c JOIN fluxhub_upload_session u ON u.content_id=c.content_id
                JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                WHERE c.content_id=t.content_id AND u.verified_sha256=t.source_sha256
                  AND c.creator_account_id=t.owner_id AND """ + SOURCE_GATE + """)
                OR t.stale_since IS NOT NULL)
              AND (t.stale_since IS NULL OR t.stale_since<=now()-interval '24 hours')
            ORDER BY t.stale_since NULLS LAST,t.content_id LIMIT 1 FOR UPDATE OF t SKIP LOCKED""")
        row=cur.fetchone()
        if not row:
            return "idle"
        cid,digest,owner,state,reserved,stale_since=row
        # Coordinate with withdrawal or republication of an existing source.
        cur.execute("SELECT 1 FROM content_item WHERE content_id=%s FOR UPDATE",(cid,))
        cur.fetchone()
        eligible=_source_still_eligible(cur,cid,digest,owner)
        if eligible and state!="failed":
            cur.execute("UPDATE mobster_video_thumbnail SET stale_since=NULL WHERE content_id=%s",(cid,))
            return "retained"
        if eligible and state=="failed" and reserved==0:
            cur.execute("UPDATE mobster_video_thumbnail SET stale_since=NULL WHERE content_id=%s",(cid,))
            return "retained"
        if stale_since is None:
            cur.execute("UPDATE mobster_video_thumbnail SET stale_since=clock_timestamp() WHERE content_id=%s",(cid,))
            return "marked"
        # Exact deterministic derivative key; no mutable or user-provided paths.
        if reserved:
            storage.delete_object(poster_key(cid,digest))
        cur.execute("UPDATE content_item SET has_thumbnail=EXISTS (SELECT 1 FROM mobster_custom_video_thumbnail custom WHERE custom.content_id=content_item.content_id) WHERE content_id=%s",(cid,))
        if eligible:
            cur.execute("""UPDATE mobster_video_thumbnail SET reserved_bytes=0,
                thumbnail_sha256=NULL,object_version=NULL,stale_since=NULL WHERE content_id=%s""",(cid,))
        else:
            cur.execute("DELETE FROM mobster_video_thumbnail WHERE content_id=%s",(cid,))
        return "cleaned"
