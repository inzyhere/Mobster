"""Persist verified VOD packages; no public bucket or user-controlled keys."""
import json
import re
import shutil
import tempfile
import uuid
from pathlib import Path

from .storage_lifecycle import quota_limits, reserve_capacity
from .video_thumbnail import download_bounded
from .video_hls import build_package, MAX_PACKAGE_BYTES, MAX_PLAYLIST_BYTES, MAX_SEGMENT_BYTES
from .video_rendition import MAX_SOURCE, QUALITIES

LOCK = "mobster:hls-package:v1"
RELATIVE = re.compile(r"master\.m3u8|(?:144|240|360|480|720|1080)/(?:index\.m3u8|seg[0-9]{3}\.ts)")
HASH = re.compile(r"[0-9a-f]{64}")
# Start conservatively on the existing free infrastructure. All actual output
# is charged; no separate worker or provider plan is provisioned.
TIERS = (144,240,360,480,720,1080)


def object_key(package_id, relative):
    if not isinstance(relative,str) or not RELATIVE.fullmatch(relative):
        raise ValueError("invalid HLS object path")
    return "private/mobster/hls/"+str(uuid.UUID(str(package_id)))+"/"+relative


def inventory_rows(inventory):
    def row(path, info, limit):
        n,digest=info["sizeBytes"],info["sha256"]
        if type(n) is not int or not 1<=n<=limit or not isinstance(digest,str) or not HASH.fullmatch(digest):
            raise ValueError("invalid HLS inventory object")
        if not RELATIVE.fullmatch(path):
            raise ValueError("invalid HLS inventory path")
        return path,n,digest
    rows=[row("master.m3u8",inventory["master"],MAX_PLAYLIST_BYTES)]
    seen=set()
    for v in inventory["variants"]:
        q=v["quality"]
        if type(q) is not int or q not in QUALITIES or q in seen:
            raise ValueError("invalid HLS inventory tier")
        seen.add(q)
        rows.append(row(f"{q}/index.m3u8",v["playlist"],MAX_PLAYLIST_BYTES))
        if not 1<=len(v["segments"])<=31:
            raise ValueError("invalid HLS inventory count")
        for index,seg in enumerate(v["segments"]):
            if seg["name"]!=f"seg{index:03d}.ts":
                raise ValueError("invalid HLS inventory sequence")
            rows.append(row(f"{q}/{seg['name']}",seg,MAX_SEGMENT_BYTES))
    if len(seen)<2 or sum(r[1] for r in rows)!=inventory["totalBytes"] or not 1<=inventory["totalBytes"]<=MAX_PACKAGE_BYTES:
        raise ValueError("invalid HLS package budget")
    return rows


def _lock(cur):
    cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))",(LOCK,))
    return cur.fetchone()[0]


def _eligible(cur,cid,digest,version,owner):
    cur.execute("""SELECT 1 FROM mobster_caption_source WHERE content_id=%s
        AND source_sha256=%s AND source_version=%s AND owner_id=%s
        AND provider='neon_object_storage'""",(cid,digest,version,owner))
    return cur.fetchone() is not None


def _finish(cur,pid,token,state):
    cur.execute("""UPDATE mobster_hls_package SET state=CASE WHEN state='staging' AND %s='pending' THEN 'failed' ELSE %s END,
        lease_token=NULL,lease_until=NULL,next_attempt_at=now()+interval '1 hour'
        WHERE package_id=%s AND lease_token=%s AND lease_until>now()
        AND state IN ('processing','staging')""",(state,state,pid,token))


def _owned(cur,pid,token,state):
    cur.execute("""SELECT 1 FROM mobster_hls_package WHERE package_id=%s
        AND lease_token=%s AND lease_until>now() AND state=%s
        AND stale_since IS NULL FOR UPDATE""",(pid,token,state))
    return cur.fetchone() is not None


def _expire_claims(cur):
    cur.execute("""WITH expired AS (
        SELECT package_id FROM mobster_hls_package
        WHERE state IN ('processing','staging') AND lease_until<=now()
        FOR UPDATE SKIP LOCKED)
        UPDATE mobster_hls_package p SET
        state=CASE WHEN p.state='staging' OR p.attempts>=3 THEN 'failed' ELSE 'pending' END,
        lease_token=NULL,lease_until=NULL,next_attempt_at=now()
        FROM expired e WHERE p.package_id=e.package_id""")


def process_one(connection,storage,*,should_stop=lambda:False):
    if (should_stop() or getattr(storage,"PROVIDER",None)!="neon_object_storage"
            or not shutil.which("ffmpeg") or not shutil.which("ffprobe")):
        return False
    token=str(uuid.uuid4())
    with connection.cursor() as cur:
        if not _lock(cur):
            return False
        # An interrupted upload is never re-encoded over a previously reserved
        # key. Its entire planned inventory remains available for cleanup.
        _expire_claims(cur)
        cur.execute("""SELECT 1 FROM mobster_hls_package WHERE state IN ('processing','staging')
            AND lease_until>now() LIMIT 1""")
        if cur.fetchone():
            return False
        cur.execute("""SELECT s.content_id::text,s.owner_id::text,s.source_ref,s.source_sha256,
            s.source_version,s.size_bytes,p.package_id::text
            FROM mobster_caption_source s JOIN content_item c ON c.content_id=s.content_id
            LEFT JOIN mobster_hls_package p ON p.content_id=s.content_id
                AND p.source_sha256=s.source_sha256 AND p.source_version=s.source_version
            WHERE s.provider='neon_object_storage' AND s.size_bytes BETWEEN 1 AND %s
              AND (p.package_id IS NULL OR (p.state='pending' AND p.attempts<3
                   AND p.next_attempt_at<=now() AND p.stale_since IS NULL
                   AND p.reserved_bytes=0 AND p.inventory IS NULL))
            ORDER BY s.published_at,s.content_id LIMIT 1 FOR UPDATE OF c SKIP LOCKED""",(MAX_SOURCE,))
        row=cur.fetchone()
        if not row:
            return False
        cid,owner,key,digest,version,size,pid=row
        if pid is None:
            pid=str(uuid.uuid4())
            cur.execute("""INSERT INTO mobster_hls_package(package_id,content_id,owner_id,source_sha256,
                source_version,state,attempts,lease_token,lease_until)
                VALUES (%s,%s,%s,%s,%s,'processing',1,%s,now()+interval '45 minutes')
                RETURNING attempts""",(pid,cid,owner,digest,version,token))
        else:
            cur.execute("""UPDATE mobster_hls_package SET state='processing',attempts=attempts+1,
                lease_token=%s,lease_until=now()+interval '45 minutes'
                WHERE package_id=%s RETURNING attempts""",(token,pid))
        attempt=cur.fetchone()[0]
    connection.commit()
    staged=False
    try:
        with tempfile.TemporaryDirectory(prefix="mobster-hls-") as folder:
            root=Path(folder)
            source=root/"source"
            output=root/"package"
            if storage.get_object_version(key,digest)!=version:
                raise ValueError("original changed")
            download_bounded(storage,key,source,int(size),digest)
            inventory=build_package(source,output,TIERS)
            with connection.cursor() as cur:
                if not _owned(cur,pid,token,"processing"):
                    return False
                if not _eligible(cur,cid,digest,version,owner):
                    _finish(cur,pid,token,"failed")
                    return True
                if inventory is None:
                    _finish(cur,pid,token,"unsupported")
                    return True
                if should_stop():
                    _finish(cur,pid,token,"failed" if attempt>=3 else "pending")
                    return True
                rows=inventory_rows(inventory)
                owner_limit,total_limit=quota_limits()
                if not reserve_capacity(cur,owner,inventory["totalBytes"],owner_limit=owner_limit,total_limit=total_limit):
                    # A quota shortage is not a failed encode attempt.
                    cur.execute("""UPDATE mobster_hls_package SET attempts=attempts-1,state='pending',
                        lease_token=NULL,lease_until=NULL,next_attempt_at=now()+interval '6 hours'
                        WHERE package_id=%s AND lease_token=%s""",(pid,token))
                    return True
                cur.execute("""UPDATE mobster_hls_package SET state='staging',reserved_bytes=%s,
                    inventory=%s::jsonb,lease_until=now()+interval '10 minutes'
                    WHERE package_id=%s AND lease_token=%s""",(inventory["totalBytes"],json.dumps(inventory),pid,token))
                cur.executemany("""INSERT INTO mobster_hls_object(package_id,relative_path,size_bytes,sha256)
                    VALUES (%s,%s,%s,%s)""",[(pid,*r) for r in rows])
            connection.commit()
            staged=True
            # Upload segments first. No object is served until the entire
            # package has been read back and committed as ready.
            rows.sort(key=lambda r:(r[0]=="master.m3u8",r[0].endswith(".m3u8"),r[0]))
            for relative,n,sha in rows:
                if should_stop():
                    raise RuntimeError("worker stopping")
                with connection.cursor() as cur:
                    if not _owned(cur,pid,token,"staging"):
                        return False
                    if not _eligible(cur,cid,digest,version,owner):
                        raise ValueError("source withdrawn")
                    cur.execute("""UPDATE mobster_hls_package SET lease_until=now()+interval '10 minutes'
                        WHERE package_id=%s AND lease_token=%s""",(pid,token))
                    # The package row lock coordinates this bounded write with
                    # recovery and cleanup, even if a lease expires mid-request.
                    path=output/relative
                    dest=object_key(pid,relative)
                    mime="application/vnd.apple.mpegurl" if relative.endswith(".m3u8") else "video/mp2t"
                    with path.open("rb") as stream:
                        storage.client.put_object(Bucket=storage.bucket,Key=dest,Body=stream,
                            ContentLength=n,ContentType=mime,CacheControl="private, no-store")
                    check=root/"readback"
                    download_bounded(storage,dest,check,n,sha)
                    check.unlink(missing_ok=True)
                    observed=storage.get_object_version(dest,sha)
                    if not isinstance(observed,str) or not observed:
                        raise ValueError("missing stored object version")
                    cur.execute("""UPDATE mobster_hls_object SET object_version=%s
                        WHERE package_id=%s AND relative_path=%s AND deleted_at IS NULL""",(observed,pid,relative))
                    if cur.rowcount!=1:
                        raise RuntimeError("package inventory changed")
                connection.commit()
            with connection.cursor() as cur:
                if not _owned(cur,pid,token,"staging"):
                    return False
                if storage.get_object_version(key,digest)!=version or not _eligible(cur,cid,digest,version,owner):
                    raise ValueError("original changed before publication")
                cur.execute("""SELECT count(*),COALESCE(sum(size_bytes),0),
                    count(*) FILTER (WHERE object_version IS NULL OR deleted_at IS NOT NULL)
                    FROM mobster_hls_object WHERE package_id=%s""",(pid,))
                count,total,missing=cur.fetchone()
                if count!=len(rows) or total!=inventory["totalBytes"] or missing:
                    raise ValueError("incomplete stored package")
                _finish(cur,pid,token,"ready")
            connection.commit()
    except Exception:
        connection.rollback()
        with connection.cursor() as cur:
            _finish(cur,pid,token,"failed" if staged or attempt>=3 else "pending")
        connection.commit()
    return True


def cleanup_one(connection,storage):
    """One exact ledger object per call, never delete an original or list a bucket."""
    if getattr(storage,"PROVIDER",None)!="neon_object_storage":
        return "idle"
    with connection.cursor() as cur:
        if not _lock(cur):
            return "busy"
        _expire_claims(cur)
        cur.execute("""SELECT p.package_id::text,p.content_id::text,p.owner_id::text,
            p.source_sha256,p.source_version,p.state,p.reserved_bytes,p.stale_since
            FROM mobster_hls_package p
            WHERE p.state NOT IN ('processing','staging')
              AND (p.stale_since IS NOT NULL OR (p.state='failed' AND p.reserved_bytes>0)
                OR NOT EXISTS (SELECT 1 FROM mobster_caption_source s
                    WHERE s.content_id=p.content_id AND s.source_sha256=p.source_sha256
                    AND s.source_version=p.source_version AND s.owner_id=p.owner_id
                    AND s.provider='neon_object_storage'))
              AND (p.stale_since IS NULL OR p.stale_since<=now()-interval '24 hours')
            ORDER BY p.stale_since NULLS LAST,p.package_id LIMIT 1 FOR UPDATE OF p SKIP LOCKED""")
        row=cur.fetchone()
        if not row:
            return "idle"
        pid,cid,owner,digest,version,state,reserved,stale=row
        eligible=_eligible(cur,cid,digest,version,owner)
        if eligible and state!="failed":
            cur.execute("UPDATE mobster_hls_package SET stale_since=NULL WHERE package_id=%s",(pid,))
            return "retained"
        if stale is None:
            cur.execute("UPDATE mobster_hls_package SET stale_since=now() WHERE package_id=%s",(pid,))
            return "marked"
        # Commit retirement before deleting anything: a lost acknowledgement
        # or provider error must never allow a damaged package to be restored.
        if state!="failed":
            cur.execute("UPDATE mobster_hls_package SET state='failed' WHERE package_id=%s",(pid,))
            return "retired"
        cur.execute("""SELECT relative_path FROM mobster_hls_object WHERE package_id=%s
            AND deleted_at IS NULL ORDER BY relative_path LIMIT 1 FOR UPDATE""",(pid,))
        item=cur.fetchone()
        if item:
            relative=item[0]
            storage.delete_object(object_key(pid,relative))
            cur.execute("UPDATE mobster_hls_object SET deleted_at=now() WHERE package_id=%s AND relative_path=%s",
                        (pid,relative))
            return "object_cleaned"
        if eligible:
            cur.execute("DELETE FROM mobster_hls_object WHERE package_id=%s",(pid,))
            cur.execute("""UPDATE mobster_hls_package SET reserved_bytes=0,inventory=NULL,stale_since=NULL
                WHERE package_id=%s""",(pid,))
        else:
            cur.execute("DELETE FROM mobster_hls_package WHERE package_id=%s",(pid,))
        return "cleaned"
