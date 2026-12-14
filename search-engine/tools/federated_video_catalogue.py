"""Bounded public PeerTube publisher discovery; candidates, never index admission."""
import json
from pathlib import Path
import time
from urllib.parse import urlencode, urlsplit

from discover_video_publishers import atomic_write
from video_ingestion import candidate_host, is_navigation
from mobster.video_search import public_url, document_page
from mobster.video_sitemap_crawler import fetch, robots_policy, MAX_ROBOTS

DIRECTORY="https://instances.joinpeertube.org"
HOSTS_PER_ROUND=4
PAGE=30
MAX_JSON=2*1024*1024
MAX_HOSTS=256
MAX_PENDING=HOSTS_PER_ROUND*PAGE


def public_json(origin,path,*,fetcher=fetch,sleep=time.sleep):
    allowed,_,delay=robots_policy(fetcher(origin+"/robots.txt",origin,MAX_ROBOTS))
    url=origin+path
    if not allowed(url):
        raise ValueError("publisher robots policy denied catalogue")
    sleep(delay)
    raw=fetcher(url,origin,MAX_JSON,accept="application/json")
    payload=json.loads(raw)
    if (not isinstance(payload,dict) or not isinstance(payload.get("data"),list)
            or type(payload.get("total")) is not int or payload["total"]<0):
        raise ValueError("invalid catalogue response")
    return payload


def host_name(value):
    if not isinstance(value,str) or len(value)>253 or any(not(c.isascii() and (c.isalnum() or c in ".-")) for c in value):
        return None
    value=value.lower()
    return value if public_url("https://"+value) and candidate_host("https://"+value)==value else None


def local_urls(host,items):
    out=[]
    for item in items:
        if not isinstance(item,dict) or item.get("isLocal") is not True:
            continue
        privacy=item.get("privacy")
        if not isinstance(privacy,dict) or privacy.get("id")!=1:
            continue
        url=public_url(item.get("url"))
        if not url or candidate_host(url)!=host or document_page(url) or is_navigation(url):
            continue
        if not urlsplit(url).path.startswith(("/w/","/videos/watch/")):
            continue
        out.append(url)
    return list(dict.fromkeys(out))


def load(path):
    if not path.exists():
        return {"directory_offset":0,"publishers":{},"pending":[],"next_due":0}
    if path.stat().st_size>1024*1024:
        raise ValueError("oversized federation checkpoint")
    state=json.loads(path.read_text())
    if (not isinstance(state.get("publishers"),dict) or len(state["publishers"])>MAX_HOSTS
            or not isinstance(state.get("pending"),list) or len(state["pending"])>MAX_PENDING
            or any(not isinstance(u,str) or not public_url(u) for u in state["pending"])):
        raise ValueError("invalid federation checkpoint")
    return state


def discover_catalogue(path,*,now=None,request=public_json):
    now=int(time.time()) if now is None else now
    path.parent.mkdir(parents=True,exist_ok=True)
    state=load(path)
    if state["pending"] or now<state["next_due"]:
        return state["pending"]
    offset=state["directory_offset"]
    try:
        directory=request(DIRECTORY,"/api/v1/instances?"+urlencode({"start":offset,"count":HOSTS_PER_ROUND}))
        if len(directory["data"])>HOSTS_PER_ROUND:
            raise ValueError("directory page exceeds budget")
    except (OSError,ValueError,EOFError):
        state["next_due"]=now+3600
        atomic_write(path,json.dumps(state).encode())
        return []
    hosts=list(dict.fromkeys(h for item in directory["data"] if isinstance(item,dict)
                             and (h:=host_name(item.get("host")))))
    state["directory_offset"]=offset+len(directory["data"]) if directory["data"] and offset+len(directory["data"])<directory["total"] else 0
    for host in hosts:
        if host not in state["publishers"] and len(state["publishers"])>=MAX_HOSTS:
            continue
        publisher=state["publishers"].setdefault(host,{"offset":0,"next_due":0})
        if now<publisher["next_due"]:
            continue
        start=publisher["offset"]
        try:
            page=request("https://"+host,"/api/v1/videos?"+urlencode({"start":start,"count":PAGE,"sort":"-publishedAt","isLocal":"true"}))
            if len(page["data"])>PAGE:
                raise ValueError("catalogue page exceeds budget")
            state["pending"].extend(local_urls(host,page["data"]))
            more=bool(page["data"]) and start+len(page["data"])<page["total"]
            publisher.update(offset=start+len(page["data"]) if more else 0,
                             next_due=now+(1800 if more else 86400))
        except (OSError,ValueError,EOFError):
            publisher["next_due"]=now+3600
    state["pending"]=list(dict.fromkeys(state["pending"]))
    state["next_due"]=now+1800
    atomic_write(path,json.dumps(state).encode())
    return state["pending"]


def acknowledge_catalogue(path,accepted):
    if not path.exists() or not accepted:
        return
    state=load(path)
    state["pending"]=[u for u in state["pending"] if u not in accepted]
    atomic_write(path,json.dumps(state).encode())
