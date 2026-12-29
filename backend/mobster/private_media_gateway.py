"""Revocable original-media delivery. URLs contain identifiers, not credentials.

Never redirect the client to storage. Unsupported private media paths fail
closed while public accounts retain the existing delivery adapter.
"""
from __future__ import annotations
import os
import re
import uuid
from threading import BoundedSemaphore
from .ephemeral_api import enabled, current_session, viewer as viewer_context, Problem
from .resource_budget import charge, limit

PREFIX = "/media/private-original/"
DRAIN_SECONDS = 900  # Maximum historical attachment-signing lifetime.
STREAM_SLOTS = BoundedSemaphore(4)  # Per worker: bound private upstream connections.
CHUNK_BYTES = 1024 * 1024
MIME_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif", "image/bmp",
              "video/mp4", "video/webm", "video/quicktime", "audio/mpeg",
              "audio/mp3", "audio/mp4", "audio/aac", "audio/ogg",
              "application/ogg", "audio/flac", "audio/wav", "audio/amr", "audio/amr-wb"}
SOURCES = {"catalogue_asset", "social_post", "profile_avatar"}
KINDS = {"video", "audio", "image"}


def origin():
    raw = os.getenv("MOBSTER_PRIVATE_MEDIA_ORIGIN", "").rstrip("/")
    return raw if re.fullmatch(r"https://[A-Za-z0-9.-]+", raw) else None


def available():
    return (enabled("PRIVATE_ORIGINAL_GATEWAY") and bool(origin()) and
            all(limit(scope)>0 for scope in ("private_provider_read","private_egress","private_origin_operations")))


def protected_author(cursor, account):
    """Lock against an account-mode transition until the calling grant commits."""
    cursor.execute("SELECT account_id FROM fluxhub_account WHERE account_id=%s FOR SHARE", (account,))
    if not cursor.fetchone():
        return True
    # The lock acquisition and state lookup cannot share one snapshot: the
    # account transition may have committed while the grant waited on the lock.
    cursor.execute("""SELECT EXISTS (SELECT FROM mobster_account_privacy p
        WHERE p.account_id=%s AND p.account_mode='private') OR
        EXISTS (SELECT FROM mobster_private_media_transition t WHERE t.account_id=%s)""", (account,account))
    return bool(cursor.fetchone()[0])


def protected_assets(connection, assets):
    """Batch lock owners, then inspect current account/transition mode."""
    ids=sorted({str(asset) for asset in assets})
    if not ids:
        return set()
    with connection.cursor() as c:
        c.execute("""SELECT a.account_id FROM fluxhub_account a WHERE EXISTS (
            SELECT 1 FROM content_item i WHERE i.content_id=ANY(%s::uuid[])
            AND i.creator_account_id=a.account_id) ORDER BY a.account_id FOR SHARE OF a""", (ids,))
        owners=[row[0] for row in c.fetchall()]
        c.execute("""SELECT i.content_id FROM content_item i
            WHERE i.content_id=ANY(%s::uuid[]) AND i.creator_account_id=ANY(%s::uuid[])
            AND NOT EXISTS(SELECT FROM mobster_account_privacy p WHERE p.account_id=i.creator_account_id
            AND p.account_mode='private') AND NOT EXISTS(SELECT FROM mobster_private_media_transition t
            WHERE t.account_id=i.creator_account_id)""",(ids,owners))
        public={str(row[0]) for row in c.fetchall()}
    return set(ids)-public


def protected_asset(connection, asset):
    # Enforcement is unconditional even when enrollment is disabled. Missing
    # assets, schema or owner rows cannot authorize a direct provider grant.
    return str(asset) in protected_assets(connection,[asset])


def start_drain(c, account):
    """Caller holds the account's exclusive update lock."""
    c.execute("""INSERT INTO mobster_private_media_transition(account_id,drain_until)
        VALUES(%s,clock_timestamp()+interval '900 seconds') ON CONFLICT(account_id) DO NOTHING""", (account,))
    c.execute("""SELECT drain_until,drain_until<=clock_timestamp()
        FROM mobster_private_media_transition WHERE account_id=%s""", (account,))
    until, completed = c.fetchone()
    return None if completed else until.isoformat()


def clear_drain(c, account):
    c.execute("DELETE FROM mobster_private_media_transition WHERE account_id=%s", (account,))


def gateway_url(asset, item):
    if not available():
        return None
    source, kind = item.get("sourceType"), item.get("mediaType")
    if source not in SOURCES or kind not in KINDS:
        return None
    try:
        asset, item_id = str(uuid.UUID(str(asset))), str(uuid.UUID(str(item["contentId"])))
    except (TypeError, ValueError, KeyError):
        return None
    return origin() + "/v1" + PREFIX + source + "/" + item_id + "/" + asset + "/" + kind


def _range(raw, size):
    if not raw:
        return None
    match = re.fullmatch(r"bytes=(\d{0,12})-(\d{0,12})", raw)
    if not match or not any(match.groups()):
        raise ValueError("invalid range")
    left, right = match.groups()
    if not left:
        count = int(right)
        if count <= 0:
            raise ValueError("invalid range")
        return max(size-count, 0), size-1
    start = int(left)
    end = min(int(right), size-1) if right else size-1
    if start >= size or end < start:
        raise ValueError("invalid range")
    return start, end


def _parse(path):
    suffix = path.removeprefix(PREFIX)
    source, item, asset, kind = suffix.split("/")
    item, asset = str(uuid.UUID(item)), str(uuid.UUID(asset))
    if source not in SOURCES or kind not in KINDS or path != PREFIX + "/".join((source,item,asset,kind)):
        raise ValueError("invalid original route")
    if source != "social_post" and item != asset:
        raise ValueError("invalid item")
    return asset, {"sourceType": source, "mediaType": kind, "contentId": item}


def _authorize(db, api, viewer, token, asset, item, *, inspect_origin=True):
    from .media_delivery import NeonMediaDeliveryAdapter
    # Explicit same-session, active account and current audience on every GET/HEAD.
    with db.cursor() as c:
        current_session(c, viewer, token)
        c.execute("""SELECT creator_account_id,mobster_audience(%s,creator_account_id,'signed_in')
            FROM content_item WHERE content_id=%s""", (viewer,asset))
        row = c.fetchone()
        # The selected dedicated avatar is intentionally public profile
        # metadata. _verified_asset independently requires its exact owner,
        # active selection, safety and no block. Ordinary media never bypasses
        # the audience check.
        if not row or (not row[1] and item.get("sourceType") != "profile_avatar"):
            return None
        if not protected_author(c,row[0]):
            return None
    delivery = api.media_delivery
    if not isinstance(delivery, NeonMediaDeliveryAdapter):
        delivery = getattr(delivery, "existing", None)
    if type(delivery) is not NeonMediaDeliveryAdapter:
        return None
    verified = delivery._verified_asset(db, asset, item, viewer, inspect_origin=inspect_origin)
    if not verified:
        return None
    _,key,version,digest,mime,_ = verified
    if mime not in MIME_TYPES:
        return None
    with db.cursor() as c:
        c.execute("""SELECT actual_size_bytes FROM fluxhub_upload_session
            WHERE content_id=%s AND verified_sha256=%s AND object_version=%s
              AND state='verified' AND storage_object_key=%s""", (asset,digest,version,key))
        row = c.fetchone()
    if not row or not 0 < int(row[0]) <= 5*1024**3:
        return None
    return delivery.storage,key,version,mime,int(row[0])


class _AuthorizedStream:
    """Own the provider body and slot even if WSGI never iterates the response."""
    def __init__(self,body,length,api,viewer,token,asset,item,grant):
        self.body,self.remaining=body,length
        self.api,self.viewer,self.token=api,viewer,token
        self.asset,self.item,self.grant=asset,item,grant
        self.closed=False
    def __iter__(self):
        return self
    def __next__(self):
        if self.closed or not self.remaining:
            self.close()
            raise StopIteration
        marker=viewer_context.set(self.viewer)
        try:
            with self.api.connection_factory() as db:
                current=_authorize(db,self.api,self.viewer,self.token,self.asset,self.item,inspect_origin=False)
            if current != self.grant:
                self.close()
                raise StopIteration
            chunk=self.body.read(min(self.remaining,CHUNK_BYTES))
            if not chunk:
                self.close()
                raise StopIteration
            self.remaining-=len(chunk)
            return chunk
        except Exception:
            self.close()
            raise
        finally:
            viewer_context.reset(marker)
    def close(self):
        if not self.closed:
            self.closed=True
            try:
                self.body.close()
            finally:
                STREAM_SLOTS.release()


def serve(api,environ,start):
    method=environ.get("REQUEST_METHOD","GET").upper()
    headers=[("Cache-Control","private, no-store"),("Vary","Authorization"),
             ("Referrer-Policy","no-referrer"),("X-Content-Type-Options","nosniff")]
    def reject(status, extra=()):
        start(status,headers+[("Content-Length","0"),*extra])
        return [b""]
    if method not in ("HEAD","GET"):
        return reject("405 Method Not Allowed", (("Allow","GET, HEAD"),))
    if not available() or environ.get("QUERY_STRING"):
        return reject("404 Not Found")
    body=None
    slot=False
    try:
        asset,item=_parse(environ["PATH_INFO"])
        viewer=api._account_id(environ)
        if not viewer:
            return reject("401 Unauthorized")
        token=api._header(environ,"Authorization").split()[1]
        with api.connection_factory() as db:
            grant=_authorize(db,api,viewer,token,asset,item,inspect_origin=False)
            if not grant:
                return reject("404 Not Found")
            storage,key,version,mime,size=grant
            try:
                span=_range(environ.get("HTTP_RANGE",""),size)
            except ValueError:
                return reject("416 Range Not Satisfiable",(("Content-Range",f"bytes */{size}"),))
            status="206 Partial Content" if span else "200 OK"
            first,last=span or (0,size-1)
            length=last-first+1
            response_headers=headers+[("Content-Type",mime),("Content-Length",str(length)),("Accept-Ranges","bytes")]
            if span:
                response_headers.append(("Content-Range",f"bytes {first}-{last}/{size}"))
            if method=="HEAD":
                start(status,response_headers)
                return [b""]
            # Immutable provider identity; no arbitrary URL, no redirect, no public cache.
            parts=version.split(":",3)
            params={"Bucket":storage.bucket,"Key":key,"IfMatch":'"'+parts[2]+'"'}
            if span:
                params["Range"]=f"bytes={first}-{last}"
            if not STREAM_SLOTS.acquire(blocking=False):
                return reject("503 Service Unavailable",(("Retry-After","2"),))
            slot=True
            # Reserve the entire requested span before provider I/O. Charge
            # even failed/abandoned transfers to prevent retry or restart bypass.
            with db.cursor() as c:
                charge(c,"private_provider_read",length)
                charge(c,"private_egress",length)
                charge(c,"private_origin_operations",2)
            db.commit()
            if storage.get_object_version(key,parts[1])!=version:
                return reject("503 Service Unavailable")
            result=storage.client.get_object(**params)
            body=result["Body"]
            if int(result.get("ContentLength",-1))!=length or (span and result.get("ContentRange")!=f"bytes {first}-{last}/{size}"):
                body.close()
                STREAM_SLOTS.release()
                slot=False
                return reject("503 Service Unavailable")
        start(status,response_headers)
        stream=_AuthorizedStream(body,length,api,viewer,token,asset,item,grant)
        slot=False  # Stream now owns the slot and provider body.
        return stream
    except Problem as exc:
        if body: body.close()
        if exc.status==429:
            return reject("429 Too Many Requests")
        return reject("401 Unauthorized")
    except (ValueError,TypeError,KeyError,PermissionError):
        if body: body.close()
        return reject("404 Not Found")
    except Exception:
        if body: body.close()
        return reject("503 Service Unavailable")
    finally:
        if slot:
            STREAM_SLOTS.release()
