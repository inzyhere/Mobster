"""Bounded stratified sampling of public Common Crawl ZipNum index ranges."""
import gzip
import hashlib
import io
import json
import re
import time
from collections import defaultdict
from pathlib import Path
from http.client import HTTPException
from urllib.parse import urlsplit, unquote
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError
from email.utils import parsedate_to_datetime

from common_crawl_index_sample import BASE, CRAWL, NoRedirect
from common_crawl_cdx_manifest import INDEX_BASE
from urllib.parse import urlencode
from discover_video_publishers import atomic_write
from open_web_video_seeds import WATCH, DOCUMENT, SENSITIVE
from mobster.video_search import public_url, document_page
from video_ingestion import candidate_host, is_navigation

WINDOW=65536
BLOCK_MAX=2*1024*1024
EXPANDED_MAX=16*1024*1024
STRATA=32
ROUNDS=4
MAX_CANDIDATES=1200
PER_HOST=8
RECENT_ADMITTED=4096


def seed_digest(url):
    return hashlib.sha256(url.encode('utf-8')).hexdigest()


def request_range(client,path,start,length,*,size=None):
    req=Request(BASE+path,headers={"Range":f"bytes={start}-{start+length-1}",
                    "Accept-Encoding":"identity","User-Agent":"MobsterIndexSample/1.0"})
    with client.open(req,timeout=30) as r:
        if r.status!=206 or r.headers.get("Content-Encoding","identity").lower()!="identity":
            raise ValueError("expected partial response")
        match=re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)",r.headers.get("Content-Range",""))
        if not match:
            raise ValueError("missing range metadata")
        a,b,total=map(int,match.groups())
        if a!=start or b!=min(start+length-1,total-1) or total<=b or (size is not None and total!=size):
            raise ValueError("incorrect range")
        raw=r.read(length+1)
        if len(raw)!=b-a+1:
            raise ValueError("incorrect range body size")
        return raw,total


def block_records(raw,*,starts_at_zero=False,ends_at_eof=False):
    lines=raw.split(b"\n")
    if not starts_at_zero:
        lines=lines[1:]
    if not ends_at_eof:
        lines=lines[:-1]
    records=[]
    for line in lines:
        parts=line.split(b"\t")
        if len(parts)!=5:
            continue
        _,filename,offset,length,_=parts
        if not re.fullmatch(rb"cdx-\d+\.gz",filename):
            continue
        if not offset.isdigit() or not length.isdigit() or len(offset)>18 or len(length)>10:
            continue
        offset,length=int(offset),int(length)
        if 0<length<=BLOCK_MAX:
            records.append((filename.decode("ascii"),offset,length))
    return records


def balanced(lanes):
    keys=sorted(lanes,key=lambda h:hashlib.sha256(h.encode()).digest())
    return [lanes[h][i] for i in range(PER_HOST) for h in keys if i<len(lanes[h])][:MAX_CANDIDATES]


def extract_block(raw,*,metrics=None,excluded=()):
    if metrics is None:
        metrics={}
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        expanded=stream.read(EXPANDED_MAX+1)
    if len(expanded)>EXPANDED_MAX:
        raise ValueError("expanded CDX block exceeds limit")
    return extract_records(expanded.splitlines(),metrics=metrics,excluded=excluded)


def extract_records(lines,*,metrics,expected_host=None,excluded=()):
    def count(key):
        metrics[key]=metrics.get(key,0)+1
    lanes=defaultdict(list)
    seen=set()
    excluded=set(excluded)
    for line in lines:
        count('raw_records')
        try:
            _,_,payload=line.split(b" ",2)
            item=json.loads(payload)
        except (ValueError,UnicodeError):
            continue
        if not isinstance(item,dict):
            continue
        count("parsed_records")
        if str(item.get("status"))!="200":
            continue
        count("http_200")
        if item.get("mime")!="text/html":
            continue
        count("html_records")
        url=public_url(item.get("url"))
        if url:
            count("public_urls")
        if not url:
            continue
        if expected_host and candidate_host(url)!=expected_host:
            count("wrong_host")
            continue
        if url in seen:
            count("duplicate")
            continue
        if excluded and seed_digest(url) in excluded:
            count("previously_admitted")
            continue
        if document_page(url) or is_navigation(url):
            count("document_or_navigation")
            continue
        p=urlsplit(url)
        path=unquote(p.path).lower()
        if re.search(SENSITIVE,(p.hostname or "")+"/"+path):
            count("sensitive_candidate")
            continue
        if re.search(DOCUMENT,path) or not (re.search(WATCH,path) or
               (path=="/watch" and re.search(r"(^|&)v=[\w-]+(&|$)",p.query))):
            count("not_watch_shaped")
            continue
        if path.endswith((".mp4",".m3u8",".mpd",".pdf",".webm")):
            continue
        count("video_shaped")
        host=candidate_host(url)
        if host and len(lanes[host])<PER_HOST:
            lanes[host].append(url)
            seen.add(url)
    return balanced(lanes)


def retry_delay(error,now):
    if not isinstance(error,HTTPError):
        return 3600
    value=(error.headers or {}).get("Retry-After","").strip()
    try:
        delay=int(value) if value.isdigit() else int(parsedate_to_datetime(value).timestamp()-now)
        return max(3600,delay)
    except (TypeError,ValueError,OverflowError):
        return 3600


def sample(work,crawl,*,now=None,client=None,read_range=request_range,sleep=time.sleep,initial_cursor=0):
    if not CRAWL.fullmatch(crawl) or type(initial_cursor) is not int or not 0<=initial_cursor<=1000000:
        raise ValueError("invalid Common Crawl collection")
    work=Path(work)
    work.mkdir(parents=True,exist_ok=True)
    path=work/"cdx-sampling.json"
    live_clock=now is None
    now=int(time.time()) if live_clock else now
    state=json.loads(path.read_text()) if path.exists() else {"crawl":crawl,"cursor":initial_cursor,"pending":[],"next_due":0}
    if state.get("crawl")!=crawl or not isinstance(state.get("pending"),list) or len(state["pending"])>MAX_CANDIDATES:
        raise ValueError("invalid sampler checkpoint")
    if state["pending"] or now<state["next_due"]:
        return state["pending"]
    recent=state.get("recent_admitted",[])
    if (not isinstance(recent,list) or len(recent)>RECENT_ADMITTED or
            any(not isinstance(x,str) or not re.fullmatch(r"[0-9a-f]{64}",x) for x in recent)):
        raise ValueError("invalid admitted candidate history")
    client=client or build_opener(ProxyHandler({}),NoRedirect())
    prefix=f"cc-index/collections/{crawl}/indexes/"
    manifest=prefix+"cluster.idx"
    lanes=defaultdict(list)
    state.setdefault("cursor",initial_cursor)
    state.update(windows_read=0,blocks_read=0,record_metrics={},status="sampling",mode="global_ranges")
    try:
        _,total=read_range(client,manifest,0,WINDOW)
        state["manifest_bytes"]=total
        cursor=state["cursor"]
        for i in range(ROUNDS):
            n=cursor+i
            stratum=(n*13)%STRATA
            pass_no=n//STRATA
            lower=total*stratum//STRATA
            upper=total*(stratum+1)//STRATA
            width=max(1,upper-lower)
            offset=min(total-1,lower+(width*(2*(pass_no%17)+1))//34)
            sleep(2)
            raw,_=read_range(client,manifest,offset,WINDOW,size=total)
            state["windows_read"]+=1
            blocks=block_records(raw,starts_at_zero=offset==0,ends_at_eof=offset+len(raw)==total)
            if blocks:
                name,begin,length=blocks[(pass_no+stratum)%len(blocks)]
                sleep(2)
                body,_=read_range(client,prefix+name,begin,length)
                extracted=extract_block(body,metrics=state["record_metrics"],excluded=recent)
                state["blocks_read"]+=1
                for u in extracted:
                    h=candidate_host(u)
                    if u not in lanes[h] and len(lanes[h])<PER_HOST:
                        lanes[h].append(u)
            state["cursor"]=n+1
            state["pending"]=balanced(lanes)
            atomic_write(path,json.dumps(state).encode())
        state["status"]="ok" if state["blocks_read"] else "no_valid_blocks"
        state["next_due"]=now+1800
        print(json.dumps({"lightweight_cdx":state["status"],"candidates":len(state["pending"]),
                          "hosts":len(lanes),"strata":STRATA,"cursor":state["cursor"]}),flush=True)
    except (OSError,ValueError,EOFError,HTTPException) as exc:
        state["pending"]=balanced(lanes)
        state["status"]="deferred"
        failed_at=int(time.time()) if live_clock else now
        try:
            state["next_due"]=failed_at+retry_delay(exc,failed_at)
        finally:
            if isinstance(exc,HTTPError):
                exc.close()
        print(json.dumps({"lightweight_cdx":"deferred","error_type":type(exc).__name__,
                          "http_status":getattr(exc,"code",None),"candidates":len(state["pending"])}),flush=True)
    atomic_write(path,json.dumps(state).encode())
    return state["pending"]


# Independent archive discovery hints, not a serving allowlist or proof
# of video content. The global range sampler still finds unknown publishers.
TARGET_PREFIXES=(("framatube.org","/w/*"),("www.ted.com","/talks/*"),
                 ("www.youtube.com","/watch*"),("plus.nasa.gov","/video/*"),
                 ("tilvids.com","/w/*"),("peer.tube","/videos/watch/*"),
                 ("video.blender.org","/w/*"))
TARGET_MAX_BYTES=2*1024*1024
TARGET_QUERIES_PER_ROUND=4

def targeted_sample(work,crawl,*,client=None,sleep=time.sleep,now=None):
    if not CRAWL.fullmatch(crawl):
        raise ValueError("invalid Common Crawl collection")
    work=Path(work)
    work.mkdir(parents=True,exist_ok=True)
    path=work/"cdx-sampling.json"
    live_clock=now is None
    now=int(time.time()) if live_clock else now
    client=client or build_opener(ProxyHandler({}),NoRedirect())
    state=json.loads(path.read_text()) if path.exists() else {"crawl":crawl,"cursor":0,"pending":[],"next_due":0}
    if state.get("crawl")!=crawl or not isinstance(state.get("pending"),list) or len(state["pending"])>MAX_CANDIDATES:
        raise ValueError("invalid sampler checkpoint")
    if state["pending"] or now<state["next_due"]:
        return state["pending"]
    recent=state.get("recent_admitted",[])
    if (not isinstance(recent,list) or len(recent)>RECENT_ADMITTED or
            any(not isinstance(x,str) or not re.fullmatch(r"[0-9a-f]{64}",x) for x in recent)):
        raise ValueError("invalid admitted candidate history")
    start=state.get("target_cursor",0)
    if type(start) is not int or not 0<=start<len(TARGET_PREFIXES):
        raise ValueError("invalid targeted cursor")
    state.update(mode="targeted_prefix",status="sampling",queries_attempted=0,
                 queries_completed=0,record_metrics={},pending=[])
    lanes=defaultdict(list)
    for i in range(TARGET_QUERIES_PER_ROUND):
        slot=(start+i)%len(TARGET_PREFIXES)
        host,prefix=TARGET_PREFIXES[slot]
        if state["queries_attempted"]:
            sleep(2)
        state["queries_attempted"]+=1
        query=urlencode({"url":host+prefix,"output":"json","filter":"status:200",
                         "limit":300,"fl":"url,status,mime"})
        req=Request(f"{INDEX_BASE}/{crawl}-index?{query}",
                    headers={"User-Agent":"MobsterIndexSample/1.0","Accept-Encoding":"identity"})
        try:
            with client.open(req,timeout=30) as response:
                raw=response.read(TARGET_MAX_BYTES+1)
            if len(raw)>TARGET_MAX_BYTES:
                raise ValueError("CDX prefix response exceeds budget")
            records=[b"key timestamp "+line for line in raw.splitlines() if line.strip()]
            if len(records)>300:
                raise ValueError("CDX prefix record limit exceeded")
            for url in extract_records(records,metrics=state["record_metrics"],expected_host=host,excluded=recent):
                if url not in lanes[host] and len(lanes[host])<PER_HOST:
                    lanes[host].append(url)
            state["queries_completed"]+=1
            state["target_cursor"]=(slot+1)%len(TARGET_PREFIXES)
            state["pending"]=balanced(lanes)
            atomic_write(path,json.dumps(state).encode())
        except HTTPError as exc:
            with exc:
                if exc.code==404:
                    state["queries_completed"]+=1
                    state["target_cursor"]=(slot+1)%len(TARGET_PREFIXES)
                    state["pending"]=balanced(lanes)
                    atomic_write(path,json.dumps(state).encode())
                    continue
                failed_at=int(time.time()) if live_clock else now
                state.update(status="deferred",next_due=failed_at+retry_delay(exc,failed_at))
                print(json.dumps({"lightweight_cdx":"deferred","http_status":exc.code,
                                  "error_type":type(exc).__name__}),flush=True)
            break
        except (OSError,ValueError,EOFError,HTTPException) as exc:
            failed_at=int(time.time()) if live_clock else now
            state.update(status="deferred",next_due=failed_at+3600)
            print(json.dumps({"lightweight_cdx":"deferred","error_type":type(exc).__name__}),flush=True)
            break
    state["pending"]=balanced(lanes)
    if state["status"]=="sampling":
        finished_at=int(time.time()) if live_clock else now
        state.update(status="ok",next_due=finished_at+1800)
    atomic_write(path,json.dumps(state).encode())
    return state["pending"]


def rotating_sample(work,crawl,*,now=None,run_global=sample,run_targeted=targeted_sample):
    """One Common Crawl lane per cycle, sharing pending URLs and cooldown.

    A rate-limited or failed request is not a reason to switch endpoints.
    Alternate only after a completed sampling round and its cooldown.
    """
    path=Path(work)/"cdx-sampling.json"
    state=json.loads(path.read_text()) if path.exists() else {}
    mode=state.get("mode","global_ranges")
    if state.get("status") in ("ok","no_valid_blocks"):
        mode="targeted_prefix" if mode=="global_ranges" else "global_ranges"
    runner=run_targeted if mode=="targeted_prefix" else run_global
    return runner(work,crawl,**({"now":now} if now is not None else {}))


def acknowledge(work,accepted):
    path=Path(work)/"cdx-sampling.json"
    if path.exists() and accepted:
        state=json.loads(path.read_text())
        admitted=[seed_digest(u) for u in state["pending"] if u in accepted]
        state["recent_admitted"]=list(dict.fromkeys([*state.get("recent_admitted",[]),*admitted]))[-RECENT_ADMITTED:]
        state["pending"]=[u for u in state["pending"] if u not in accepted]
        atomic_write(path,json.dumps(state).encode())
