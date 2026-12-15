"""Server-verified external Pulse identity. Metadata only, no media extraction."""
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import uuid
from urllib.parse import urlencode

KEY=re.compile(r"live_[0-9a-f]{64}")
HOST=re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
YOUTUBE=re.compile(r"[A-Za-z0-9_-]{11}")
PEERTUBE=re.compile(r"[A-Za-z0-9_-]{6,64}")
STATUSES={"live","upcoming","ended","unavailable","unverifiable"}


def identity(stream_key,provider,native_id):
    if not all(isinstance(v,str) for v in (stream_key,provider,native_id)):
        raise ValueError("invalid external stream identity")
    provider=provider.strip().lower()
    native_id=native_id.strip()
    if not KEY.fullmatch(stream_key) or not native_id or len(native_id)>2048:
        raise ValueError("invalid external stream identity")
    expected="live_"+hashlib.sha256((provider+"\n"+native_id).encode()).hexdigest()
    if expected!=stream_key:
        raise ValueError("external stream key mismatch")
    if provider=="youtube" and YOUTUBE.fullmatch(native_id):
        return provider,native_id
    if provider=="peertube":
        host,sep,video=native_id.partition("/")
        if sep and HOST.fullmatch(host) and PEERTUBE.fullmatch(video):
            return provider,native_id
    raise ValueError("unsupported external live identity")


def scope_id(key):
    if not KEY.fullmatch(key):
        raise ValueError("invalid external stream key")
    return str(uuid.uuid5(uuid.NAMESPACE_URL,"mobster:pulse:v2:"+key))


class _PublicHTTPS(http.client.HTTPSConnection):
    """Connect to a checked public IP, preserving TLS hostname verification."""
    def connect(self):
        addresses=socket.getaddrinfo(self.host,443,type=socket.SOCK_STREAM)
        if not addresses:
            raise OSError("provider DNS unavailable")
        ips=[ipaddress.ip_address(row[4][0]) for row in addresses]
        if any(not ip.is_global or ip.is_multicast or ip.is_reserved or
               getattr(ip,"ipv4_mapped",None) is not None for ip in ips):
            raise OSError("provider address not public")
        raw=socket.create_connection((str(ips[0]),443),timeout=3.5)
        try:
            self.sock=self._context.wrap_socket(raw,server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def _get(host,path):
    conn=_PublicHTTPS(host,443,timeout=3.5,context=ssl.create_default_context())
    try:
        conn.request("GET",path,headers={"Accept":"application/json","Accept-Encoding":"identity"})
        response=conn.getresponse()
        if response.status!=200:
            return response.status,None
        if response.getheader("Content-Encoding","identity")!="identity":
            raise ValueError("unexpected encoding")
        raw=response.read(262145)
        if len(raw)>262144:
            raise ValueError("provider response too large")
        return 200,json.loads(raw)
    finally:
        conn.close()


def verify(provider,native_id,fetch=_get):
    try:
        if provider=="youtube":
            api_key=os.getenv("YOUTUBE_DATA_API_KEY","")
            if not api_key:
                return "unverifiable"
            code,payload=fetch("www.googleapis.com","/youtube/v3/videos?"+urlencode({
                "part":"snippet,liveStreamingDetails,status","id":native_id,"key":api_key}))
            if code!=200 or not isinstance(payload,dict) or not isinstance(payload.get("items"),list):
                return "unverifiable"
            video=next((v for v in payload["items"] if isinstance(v,dict) and v.get("id")==native_id),None)
            if not video:
                return "unavailable"
            if video.get("status",{}).get("privacyStatus")!="public":
                return "unavailable"
            details=video.get("liveStreamingDetails",{})
            state=video.get("snippet",{}).get("liveBroadcastContent")
            if details.get("actualEndTime"):
                return "ended"
            if state=="live":
                return "live"
            return "upcoming" if state=="upcoming" else "unavailable"
        if provider=="peertube":
            host,video=native_id.split("/")
            allowed={v.strip().lower() for v in os.getenv("PEERTUBE_LIVE_INSTANCE_ALLOWLIST","").split(",")
                     if HOST.fullmatch(v.strip().lower())}
            if host not in allowed:
                return "unverifiable"
            code,payload=fetch(host,"/api/v1/videos/"+video)
            if code==404:
                return "unavailable"
            if code!=200 or not isinstance(payload,dict):
                return "unverifiable"
            if video not in (payload.get("uuid"),payload.get("shortUUID")) or payload.get("privacy",{}).get("id")!=1:
                return "unavailable"
            state=payload.get("state",{}).get("id")
            if type(state) is not int or type(payload.get("isLive")) is not bool:
                return "unverifiable"
            if state==4:
                return "upcoming"
            if state==5:
                return "ended"
            if state==1:
                return "live" if payload["isLive"] else "unavailable"
    except Exception:
        pass
    return "unverifiable"


def verified_status(connect,key,provider,native_id):
    """Shared cache plus pre-I/O committed daily budget. Cache misses coalesce."""
    limits={"youtube":500,"peertube":1500}
    if provider not in limits:
        return "unverifiable"
    if provider=="youtube" and not os.getenv("YOUTUBE_DATA_API_KEY"):
        return "unverifiable"
    if provider=="peertube" and native_id.split("/")[0] not in {
        v.strip().lower() for v in os.getenv("PEERTUBE_LIVE_INSTANCE_ALLOWLIST","").split(",")
    }:
        return "unverifiable"
    # Transaction-scoped lock works with pooled Postgres connections. Reserve
    # provider capacity in a separate committed transaction before network I/O.
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("SELECT status FROM mobster_pulse_live_check WHERE stream_key=%s AND expires_at>clock_timestamp()",(key,))
            row=cur.fetchone()
            if row:
                return row[0]
            cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))",("mobster:pulse:verify:"+key,))
            if not cur.fetchone()[0]:
                return "unverifiable"
            cur.execute("SELECT status FROM mobster_pulse_live_check WHERE stream_key=%s AND expires_at>clock_timestamp()",(key,))
            row=cur.fetchone()
            if row:
                return row[0]
            with connect() as budget_db:
                with budget_db.cursor() as budget:
                    budget.execute("""INSERT INTO mobster_pulse_provider_budget(provider,utc_day,checks)
                        VALUES (%s,(clock_timestamp() AT TIME ZONE 'UTC')::date,1)
                        ON CONFLICT(provider,utc_day) DO UPDATE SET checks=mobster_pulse_provider_budget.checks+1
                        WHERE mobster_pulse_provider_budget.checks<%s RETURNING checks""",(provider,limits[provider]))
                    reserved=budget.fetchone()
                budget_db.commit()
            if not reserved:
                return "unverifiable"
            status=verify(provider,native_id)
            if status not in STATUSES:
                status="unverifiable"
            cur.execute("""INSERT INTO mobster_pulse_live_check(stream_key,status,expires_at)
                VALUES (%s,%s,clock_timestamp()+interval '15 seconds')
                ON CONFLICT(stream_key) DO UPDATE SET status=EXCLUDED.status,expires_at=EXCLUDED.expires_at""",(key,status))
            db.commit()
            return status
