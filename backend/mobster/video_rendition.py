"""Bounded progressive video renditions from verified platform originals."""
import hashlib
import json
import math
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from .storage_lifecycle import quota_limits, reserve_capacity
from .video_thumbnail import download_bounded, HASH

QUALITIES = {144: 100000, 240: 250000, 360: 600000, 480: 1000000,
             720: 2200000, 1080: 4000000}
MAX_SOURCE = 128*1024**2
MAX_DURATION = 120
MAX_OUTPUT = 64*1024**2
LOCK = "mobster:rendition-worker:v1"


def output_limit(quality):
    # Upper bound for the configured bitrate, audio, MP4 overhead and muxing slack.
    return min(MAX_OUTPUT, (QUALITIES[quality]+96000)*MAX_DURATION//8*5//4+2*1024**2)


def rendition_key(cid,digest,version,quality):
    if not isinstance(digest,str) or not HASH.fullmatch(digest) or quality not in QUALITIES:
        raise ValueError("invalid rendition identity")
    if not isinstance(version,str) or not version or len(version)>4096:
        raise ValueError("invalid source version")
    return ("private/mobster/video-renditions/"+str(uuid.UUID(str(cid)))+"/"+digest+
            "/"+hashlib.sha256(version.encode()).hexdigest()+"/"+str(quality)+".mp4")


def probe(path):
    result=subprocess.run(["ffprobe","-v","error","-protocol_whitelist","file",
        "-show_entries","format=duration:stream=codec_type,codec_name,width,height,sample_aspect_ratio:stream_disposition=attached_pic:stream_side_data=rotation",
        "-of","json",str(path)],capture_output=True,timeout=25,check=True)
    if len(result.stdout)>131072:
        raise ValueError("probe output exceeds bound")
    doc=json.loads(result.stdout)
    videos=[v for v in doc.get("streams",[]) if v.get("codec_type")=="video"
            and not v.get("disposition",{}).get("attached_pic")]
    if len(videos)!=1:
        raise ValueError("exactly one video stream required")
    v=videos[0]
    width,height=int(v["width"]),int(v["height"])
    duration=float(doc["format"]["duration"])
    if (not 1<=width<=4096 or not 1<=height<=4096 or not math.isfinite(duration)
            or duration<=0 or v.get("sample_aspect_ratio") not in (None,"1:1","N/A")):
        raise ValueError("unsupported source geometry")
    rotations=[int(x["rotation"]) for x in v.get("side_data_list",[]) if "rotation" in x]
    if any(r%90 for r in rotations) or len(rotations)>1:
        raise ValueError("unsupported rotation")
    if rotations and rotations[0]%180:
        width,height=height,width
    return width,height,duration,v["codec_name"],[x["codec_name"] for x in doc["streams"] if x.get("codec_type")=="audio"]


def encode(source,destination,quality):
    w,h,duration,_,audio=probe(source)
    if min(w,h)<=quality or duration>MAX_DURATION or max(w,h)/min(w,h)>3:
        return None
    rate=QUALITIES[quality]
    limit=output_limit(quality)
    scale=f"scale=trunc(iw*{quality}/min(iw\\,ih)/2)*2:trunc(ih*{quality}/min(iw\\,ih)/2)*2,setsar=1"
    subprocess.run(["ffmpeg","-nostdin","-v","error","-y","-protocol_whitelist","file",
        "-max_alloc","67108864","-threads","1","-i",str(source),
        "-map","0:V:0","-map","0:a:0?","-map_metadata","-1","-map_chapters","-1",
        "-sn","-dn","-vf",scale,"-filter_threads","1","-c:v","libx264","-pix_fmt","yuv420p",
        "-preset","veryfast","-threads","2","-b:v",str(rate),"-maxrate",str(rate),
        "-bufsize",str(rate*2),"-c:a","aac","-b:a","96000","-ac","2",
        "-movflags","+faststart","-fs",str(limit),str(destination)],
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        timeout=240,check=True)
    ow,oh,od,codec,oa=probe(destination)
    size=destination.stat().st_size
    # Never advertise a truncated, upscaled or differently oriented rendition.
    if (min(ow,oh)!=quality or ow>w or oh>h or codec!="h264"
            or bool(audio)!=bool(oa) or (oa and oa!=["aac"])
            or abs(od-duration)>max(.15,min(.5,duration*.02))
            or not 1<=size<=limit):
        raise ValueError("rendition verification failed")
    digest=hashlib.sha256()
    with destination.open("rb") as stream:
        for chunk in iter(lambda:stream.read(1024**2),b""):
            digest.update(chunk)
    return ow,oh,size,digest.hexdigest()


def _lock(cur):
    cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))",(LOCK,))
    return cur.fetchone()[0]


def _eligible(cur,cid,digest,version,owner):
    cur.execute("""SELECT 1 FROM mobster_caption_source WHERE content_id=%s
        AND source_sha256=%s AND source_version=%s AND owner_id=%s
        AND provider='neon_object_storage'""",(cid,digest,version,owner))
    return cur.fetchone() is not None


def process_one(connection,storage):
    if getattr(storage,"PROVIDER",None)!="neon_object_storage" or not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return False
    with connection.cursor() as cur:
        if not _lock(cur):
            return False
        # A timed-out claim is charged until cleanup; do not reset its retries.
        cur.execute("""UPDATE mobster_video_rendition SET state='failed'
            WHERE state='pending' AND attempts>=3 AND next_attempt_at<=now()""")
        cur.execute("""SELECT s.content_id::text,s.owner_id::text,s.source_ref,
            s.source_sha256,s.source_version,s.size_bytes,q.quality,
            r.content_id IS NOT NULL
            FROM mobster_caption_source s JOIN content_item c ON c.content_id=s.content_id
            CROSS JOIN (VALUES (144),(240),(360),(480),(720),(1080)) q(quality)
            LEFT JOIN mobster_video_rendition r ON r.content_id=s.content_id
              AND r.source_sha256=s.source_sha256 AND r.source_version=s.source_version
              AND r.quality=q.quality
            WHERE s.provider='neon_object_storage' AND s.size_bytes BETWEEN 1 AND %s
              AND (r.content_id IS NULL OR (r.state='pending' AND r.attempts<3
                   AND r.next_attempt_at<=now() AND r.reserved_bytes>0 AND r.stale_since IS NULL))
            ORDER BY (r.content_id IS NOT NULL) DESC,s.published_at,s.content_id,q.quality
            LIMIT 1 FOR UPDATE OF c SKIP LOCKED""",(MAX_SOURCE,))
        row=cur.fetchone()
        if not row:
            return False
        cid,owner,key,digest,version,size,quality,existing=row
        ident=(cid,digest,version,quality)
        if not existing:
            owner_limit,total_limit=quota_limits()
            if not reserve_capacity(cur,owner,output_limit(quality),owner_limit=owner_limit,total_limit=total_limit):
                return False
            cur.execute("""INSERT INTO mobster_video_rendition
                (content_id,owner_id,source_sha256,source_version,quality,state,reserved_bytes)
                VALUES (%s,%s,%s,%s,%s,'pending',%s)""",(cid,owner,digest,version,quality,output_limit(quality)))
        cur.execute("""UPDATE mobster_video_rendition SET attempts=attempts+1,
            next_attempt_at=now()+interval '30 minutes'
            WHERE content_id=%s AND source_sha256=%s AND source_version=%s AND quality=%s
            RETURNING attempts""",ident)
        attempt=cur.fetchone()[0]
    connection.commit()
    # Encoding does not hold a database transaction or block playback.
    with tempfile.TemporaryDirectory(prefix="mobster-rendition-") as folder:
        source=Path(folder)/"source"
        dest=Path(folder)/"output.mp4"
        result=None
        state="failed" if attempt>=3 else "pending"
        try:
            if storage.get_object_version(key,digest)!=version:
                raise ValueError("source changed")
            download_bounded(storage,key,source,int(size),digest)
            result=encode(source,dest,quality)
            if result is None:
                state="unsupported"
        except Exception:
            result=None
        with connection.cursor() as cur:
            if not _lock(cur):
                return False
            cur.execute("""SELECT 1 FROM mobster_video_rendition WHERE content_id=%s
                AND source_sha256=%s AND source_version=%s AND quality=%s
                AND attempts=%s AND state='pending' AND next_attempt_at>now()
                AND stale_since IS NULL FOR UPDATE""",ident+(attempt,))
            if not cur.fetchone():
                return False
            if not _eligible(cur,cid,digest,version,owner):
                result=None
                state="failed"
            if result:
                w,h,n,sha=result
                object_key=rendition_key(cid,digest,version,quality)
                try:
                    if storage.get_object_version(key,digest)!=version:
                        raise ValueError("source changed")
                    with dest.open("rb") as stream:
                        storage.client.put_object(Bucket=storage.bucket,Key=object_key,Body=stream,
                            ContentLength=n,ContentType="video/mp4",CacheControl="private, no-store")
                    download_bounded(storage,object_key,Path(folder)/"verified.mp4",n,sha)
                    observed=storage.get_object_version(object_key,sha)
                    if storage.get_object_version(key,digest)!=version or not _eligible(cur,cid,digest,version,owner):
                        raise ValueError("source changed")
                    cur.execute("""UPDATE mobster_video_rendition SET state='ready',width=%s,height=%s,
                        size_bytes=%s,reserved_bytes=%s,rendition_sha256=%s,object_version=%s
                        WHERE content_id=%s AND source_sha256=%s AND source_version=%s AND quality=%s""",
                        (w,h,n,n,sha,observed)+ident)
                    return True
                except Exception:
                    pass
            cur.execute("""UPDATE mobster_video_rendition SET state=%s,next_attempt_at=now()+interval '1 hour'
                WHERE content_id=%s AND source_sha256=%s AND source_version=%s AND quality=%s""",
                (state,)+ident)
    return True


def cleanup_one(connection,storage):
    """Retire exact derivative keys; keep terminal tombstones for live originals."""
    if getattr(storage,"PROVIDER",None)!="neon_object_storage":
        return "idle"
    with connection.cursor() as cur:
        if not _lock(cur):
            return "busy"
        cur.execute("""SELECT r.content_id::text,r.source_sha256,r.source_version,r.quality,
            r.owner_id::text,r.state,r.reserved_bytes,r.stale_since
            FROM mobster_video_rendition r
            WHERE (r.state IN ('failed','unsupported') AND r.reserved_bytes>0
                OR r.stale_since IS NOT NULL OR NOT EXISTS (
                    SELECT 1 FROM mobster_caption_source s WHERE s.content_id=r.content_id
                    AND s.source_sha256=r.source_sha256 AND s.source_version=r.source_version
                    AND s.owner_id=r.owner_id AND s.provider='neon_object_storage'))
              AND (r.stale_since IS NULL OR r.stale_since<=now()-interval '24 hours')
              AND (r.state<>'pending' OR r.next_attempt_at<=now())
            ORDER BY r.stale_since NULLS LAST,r.content_id,r.quality LIMIT 1 FOR UPDATE OF r SKIP LOCKED""")
        row=cur.fetchone()
        if not row:
            return "idle"
        cid,digest,version,quality,owner,state,reserved,stale=row
        ident=(cid,digest,version,quality)
        eligible=_eligible(cur,cid,digest,version,owner)
        if eligible and state not in ("failed","unsupported"):
            cur.execute("""UPDATE mobster_video_rendition SET stale_since=NULL
                WHERE content_id=%s AND source_sha256=%s AND source_version=%s AND quality=%s""",ident)
            return "retained"
        if stale is None:
            cur.execute("""UPDATE mobster_video_rendition SET stale_since=now()
                WHERE content_id=%s AND source_sha256=%s AND source_version=%s AND quality=%s""",ident)
            return "marked"
        if reserved:
            storage.delete_object(rendition_key(cid,digest,version,quality))
        if eligible:
            cur.execute("""UPDATE mobster_video_rendition SET reserved_bytes=0,stale_since=NULL
                WHERE content_id=%s AND source_sha256=%s AND source_version=%s AND quality=%s""",ident)
        else:
            cur.execute("""DELETE FROM mobster_video_rendition
                WHERE content_id=%s AND source_sha256=%s AND source_version=%s AND quality=%s""",ident)
        return "cleaned"


def resolve_renditions(connection,storage,asset_id,source_sha,source_version,quality=None):
    """Called only after original-media authorization and version validation.

    List only verified ready renditions; sign only an explicitly selected tier.
    An unavailable derivative does not affect the original grant.
    """
    from urllib.parse import urlsplit
    if quality is not None and (type(quality) is not int or quality not in QUALITIES):
        return []
    with connection.cursor() as cur:
        cur.execute("""SELECT r.quality,r.width,r.height,r.size_bytes,r.rendition_sha256,r.object_version
            FROM mobster_video_rendition r JOIN mobster_caption_source s
                ON s.content_id=r.content_id AND s.source_sha256=r.source_sha256
                AND s.source_version=r.source_version AND s.owner_id=r.owner_id
            WHERE r.content_id=%s AND r.source_sha256=%s AND r.source_version=%s
                AND s.provider='neon_object_storage' AND r.state='ready'
                AND r.stale_since IS NULL AND r.reserved_bytes>=r.size_bytes
                AND (%s::integer IS NULL OR r.quality=%s)
            ORDER BY r.quality DESC LIMIT 6""",(asset_id,source_sha,source_version,quality,quality))
        rows=cur.fetchall()
    options=[]
    for tier,width,height,size,digest,version in rows:
        try:
            if (tier not in QUALITIES or min(width,height)!=tier or not 1<=size<=MAX_OUTPUT
                    or not isinstance(digest,str) or not HASH.fullmatch(digest)):
                continue
            key=rendition_key(asset_id,source_sha,source_version,tier)
            if storage.get_object_version(key,digest)!=version:
                continue
            item={"quality":tier,"width":width,"height":height,"sizeBytes":size,"mimeType":"video/mp4"}
            if quality is not None:
                url,lifetime=storage.create_media_url(key,"video/mp4",expires_in=300)
                parsed=urlsplit(url)
                if (len(url)>4096 or parsed.scheme!="https" or not parsed.hostname
                        or parsed.username is not None or parsed.password is not None
                        or parsed.fragment or parsed.port not in (None,443)
                        or type(lifetime) is not int or not 1<=lifetime<=300):
                    continue
                item.update(url=url,expiresInSeconds=lifetime)
            options.append(item)
        except Exception:
            continue
    return options


def optional_renditions(connection,delivery,asset,feed_item,viewer,quality=None):
    try:
        with connection.transaction():
            result=delivery.resolve_published_asset(connection,asset,purpose="renditions",
                expires_in_seconds=300,feed_item=dict(feed_item,renditionQuality=quality),account_id=viewer)
            return result if isinstance(result,list) else []
    except Exception:
        return []


def add_quality_grant(connection,delivery,result,asset,feed_item,viewer,quality=None):
    options=optional_renditions(connection,delivery,asset,feed_item,viewer,quality)
    if quality is None:
        result["qualityOptions"]=options
    else:
        # Explicit request: return the real selected tier or unchanged original.
        # The caller must compare selectedQuality before replacing active playback.
        result["selectedQuality"]=0
        for option in options:
            if option.get("quality")==quality and option.get("url"):
                result.update(url=option["url"],mimeType=option["mimeType"],
                    expiresInSeconds=option["expiresInSeconds"],selectedQuality=quality)
                break
