"""Authenticated VOD HLS capability grants; segment bytes go directly to private storage."""
import base64
import hashlib
import hmac
import json
import math
import os
import re
import time
import uuid
from urllib.parse import urlsplit

from .hls_package_storage import object_key, inventory_rows, RELATIVE
from .video_hls import FPS, SEGMENT_SECONDS

PREFIX="/media/hls/"
TTL=300
SEGMENT_TTL=60
MIME="application/vnd.apple.mpegurl"
TOKEN=re.compile(r"[A-Za-z0-9_-]{1,900}\.[A-Za-z0-9_-]{43}")
DOMAIN=b"mobster:hls:vod:v1\0"


def origin():
    if os.getenv("MOBSTER_ENABLE_HLS_DELIVERY","false").lower()!="true":
        return None
    value=os.getenv("MOBSTER_HLS_PUBLIC_ORIGIN","").rstrip("/")
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+",value):
        return None
    if not urlsplit(value).hostname:
        return None
    return value


def _uuid(value):
    return str(uuid.UUID(str(value)))


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _decode(value):
    return base64.b64decode(value+"="*(-len(value)%4),altchars=b"-_",validate=True)


def _signature(secret,body):
    return _b64(hmac.new(secret,DOMAIN+body.encode("ascii"),hashlib.sha256).digest())


def issue_token(secret,package,asset,viewer,feed_item,*,now=None):
    now=int(time.time()) if now is None else now
    source=feed_item["sourceType"]
    if source not in ("catalogue_asset","social_post") or feed_item["mediaType"]!="video":
        raise ValueError("invalid HLS source")
    item=_uuid(feed_item["contentId"])
    asset=_uuid(asset)
    if source=="catalogue_asset" and item!=asset:
        raise ValueError("invalid catalogue target")
    claims=[_uuid(package),asset,_uuid(viewer),source,item,now+TTL]
    body=_b64(json.dumps(claims,separators=(",",":")).encode("ascii"))
    return body+"."+_signature(secret,body)


def read_token(secret,token,*,now=None):
    now=int(time.time()) if now is None else now
    if not isinstance(token,str) or not TOKEN.fullmatch(token):
        raise ValueError("invalid capability")
    body,signature=token.split(".")
    if not hmac.compare_digest(signature,_signature(secret,body)):
        raise ValueError("invalid capability")
    claims=json.loads(_decode(body))
    if not isinstance(claims,list) or len(claims)!=6:
        raise ValueError("invalid claims")
    package,asset,viewer,source,item,expiry=claims
    if (type(expiry) is not int or not now<expiry<=now+TTL
            or source not in ("catalogue_asset","social_post")
            or (source=="catalogue_asset" and item!=asset)):
        raise ValueError("expired or invalid capability")
    return _uuid(package),_uuid(asset),_uuid(viewer),{"sourceType":source,"contentId":_uuid(item),"mediaType":"video"},expiry


def ready_package(connection,asset,digest,version,viewer):
    """Called only behind original-media delivery authorization/version inspection."""
    with connection.cursor() as cur:
        cur.execute("""SELECT p.package_id::text,p.inventory,p.reserved_bytes,objects.entries
            FROM mobster_hls_package p JOIN mobster_caption_source s
                ON s.content_id=p.content_id AND s.source_sha256=p.source_sha256
                AND s.source_version=p.source_version AND s.owner_id=p.owner_id
            JOIN fluxhub_account v ON v.account_id=%s AND v.account_status='active'
            CROSS JOIN LATERAL (
                SELECT COALESCE(jsonb_agg(jsonb_build_array(o.relative_path,o.size_bytes,o.sha256::text)),
                                '[]'::jsonb) AS entries
                FROM (
                    SELECT relative_path,size_bytes,sha256
                    FROM mobster_hls_object
                    WHERE package_id=p.package_id AND object_version IS NOT NULL AND deleted_at IS NULL
                    LIMIT 200
                ) o
            ) objects
            WHERE p.content_id=%s AND p.source_sha256=%s AND p.source_version=%s
                AND s.provider='neon_object_storage' AND p.state='ready'
                AND p.stale_since IS NULL AND p.reserved_bytes>0
                AND NOT EXISTS (SELECT 1 FROM account_block b
                    WHERE (b.blocker_account_id=v.account_id AND b.blocked_account_id=p.owner_id)
                       OR (b.blocker_account_id=p.owner_id AND b.blocked_account_id=v.account_id))""",
                    (viewer,asset,digest,version))
        row=cur.fetchone()
        if not row:
            return None
        pid,inventory,reserved,entries=row
        expected=inventory_rows(inventory)
        if reserved!=inventory["totalBytes"]:
            return None
        # Same complete ledger comparison, with package and objects from one
        # statement snapshot. Never trust a ready flag or count alone.
        if sorted(tuple(entry) for entry in entries)!=sorted(expected):
            return None
    return {"packageId":pid,"inventory":inventory}


def add_adaptive_grant(connection,delivery,result,asset,feed_item,viewer,secret):
    base=origin()
    if not base or not secret:
        return
    try:
        with connection.transaction():
            package=delivery.resolve_published_asset(connection,asset,purpose="hls",
                expires_in_seconds=TTL,feed_item=feed_item,account_id=viewer)
            if not isinstance(package,dict):
                return
            token=issue_token(secret,package["packageId"],asset,viewer,feed_item)
            result["adaptive"]={"url":base+"/v1"+PREFIX+token+"/master.m3u8",
                                "mimeType":MIME,"expiresInSeconds":TTL}
    except Exception:
        # Optional adaptive grant must not break ordinary playback.
        return


def manifest(inventory,relative):
    inventory_rows(inventory)
    variants=inventory["variants"]
    lines=["#EXTM3U","#EXT-X-VERSION:6","#EXT-X-INDEPENDENT-SEGMENTS"]
    if relative=="master.m3u8":
        for v in variants:
            q,w,h,bw=(v[k] for k in ("quality","width","height","bandwidth"))
            if (any(type(x) is not int for x in (q,w,h,bw)) or min(w,h)!=q
                    or max(w,h)>4096 or not 1<=bw<=100_000_000):
                raise ValueError("invalid variant metadata")
            lines.extend([f"#EXT-X-STREAM-INF:BANDWIDTH={bw},RESOLUTION={w}x{h},FRAME-RATE={FPS:.3f}",
                          f"{q}/index.m3u8"])
    else:
        q=int(relative.split("/")[0])
        v=next(v for v in variants if v["quality"]==q)
        segments=v["segments"]
        durations=[s["duration"] for s in segments]
        if any(type(d) not in (int,float) or not math.isfinite(d) or
               not 0<d<=SEGMENT_SECONDS+1/FPS for d in durations):
            raise ValueError("invalid segment duration")
        target=max(1,math.ceil(max(durations)))
        lines.extend([f"#EXT-X-TARGETDURATION:{target}","#EXT-X-MEDIA-SEQUENCE:0","#EXT-X-PLAYLIST-TYPE:VOD"])
        for s in segments:
            lines.extend([f'#EXTINF:{s["duration"]:.6f},',s["name"]])
        lines.append("#EXT-X-ENDLIST")
    return ("\n".join(lines)+"\n").encode("ascii")


def segment_url(connection,storage,package,relative,expiry):
    # A redirect must fit inside the parent capability. Avoid DB and storage
    # work when that is already impossible.
    if expiry-int(time.time())<SEGMENT_TTL:
        return None
    with connection.cursor() as cur:
        cur.execute("""SELECT o.sha256,o.object_version FROM mobster_hls_object o
            JOIN mobster_hls_package p ON p.package_id=o.package_id
            WHERE o.package_id=%s AND o.relative_path=%s AND o.deleted_at IS NULL
            AND o.object_version IS NOT NULL AND p.state='ready' AND p.stale_since IS NULL""",
                    (package,relative))
        row=cur.fetchone()
    if not row:
        return None
    digest,version=row
    key=object_key(package,relative)
    if storage.get_object_version(key,digest)!=version:
        return None
    remaining=expiry-int(time.time())
    # Existing storage adapter clamps lifetimes to at least sixty seconds.
    # Refuse a fresh redirect if it would outlive the parent capability.
    if remaining<SEGMENT_TTL:
        return None
    url,lifetime=storage.create_media_url(key,"video/mp2t",expires_in=SEGMENT_TTL)
    if not isinstance(url,str):
        return None
    # Signing can take time too; enforce the remaining lifetime again.
    remaining=expiry-int(time.time())
    parsed=urlsplit(url)
    if (len(url)>4096 or parsed.scheme!="https" or not parsed.hostname
            or parsed.username is not None or parsed.password is not None or parsed.fragment
            or parsed.port not in (None,443) or "\r" in url or "\n" in url
            or type(lifetime) is not int or not 1<=lifetime<=remaining):
        return None
    return url


def serve(api,environ,start_response):
    method=environ.get("REQUEST_METHOD","GET").upper()
    def response(status,body=b"",headers=()):
        start_response(status,[("Content-Length",str(len(body))),("Cache-Control","private, no-store"),
            ("Referrer-Policy","no-referrer"),("X-Content-Type-Options","nosniff"),*headers])
        return [b"" if method=="HEAD" else body]
    if method not in ("GET","HEAD"):
        return response("405 Method Not Allowed",headers=(("Allow","GET, HEAD"),))
    if not origin() or environ.get("QUERY_STRING",""):
        return response("404 Not Found")
    try:
        suffix=environ["PATH_INFO"][len(PREFIX):]
        token,relative=suffix.split("/",1)
        if not RELATIVE.fullmatch(relative):
            return response("404 Not Found")
        pid,asset,viewer,item,expiry=read_token(api.cursor_secret,token)
        if relative.endswith(".ts") and expiry-int(time.time())<SEGMENT_TTL:
            return response("404 Not Found")
    except (ValueError,TypeError,KeyError):
        return response("404 Not Found")
    status,body,headers="404 Not Found",b"",()
    try:
        with api.connection_factory() as db:
            package=api.media_delivery.resolve_published_asset(db,asset,purpose="hls",
                expires_in_seconds=TTL,feed_item=item,account_id=viewer)
            if (isinstance(package,dict) and package["packageId"]==pid
                    and relative in {r[0] for r in inventory_rows(package["inventory"])}
                    and int(time.time())<expiry):
                if relative.endswith(".m3u8"):
                    body=manifest(package["inventory"],relative)
                    status,headers="200 OK",(("Content-Type",MIME),)
                else:
                    url=segment_url(db,api.upload_storage,pid,relative,expiry)
                    if url:
                        status,headers="307 Temporary Redirect",(("Location",url),)
    except Exception:
        return response("503 Service Unavailable")
    return response(status,body,headers)
