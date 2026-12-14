"""Bounded public PeerTube publisher discovery; candidates, never index admission."""
import json
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from pathlib import Path
import time
from urllib.parse import urlencode, urlsplit

from discover_video_publishers import atomic_write
from video_ingestion import candidate_host, is_navigation
from mobster.video_search import public_url, document_page
from mobster.video_sitemap_crawler import fetch, robots_policy, MAX_ROBOTS, PublisherHTTPError

DIRECTORY="https://instances.joinpeertube.org"
HOSTS_PER_ROUND=4
DIRECTORY_PAGE=20
DIRECTORY_REFRESH=3600
# Independent operator-selectable catalogue bootstrap; never a robots override.
PROBE_HOSTS=("framatube.org","peer.tube","tilvids.com","video.blender.org")
PAGE=30
MAX_JSON=2*1024*1024
MAX_STATE_BYTES=16*1024*1024
MAX_PENDING=HOSTS_PER_ROUND*PAGE


class CataloguePolicyDenied(ValueError):
    pass


class CatalogueStageError(ValueError):
    def __init__(self,stage,cause):
        super().__init__(stage)
        self.stage=stage
        self.cause=cause


def failure_report(stage,host,error):
    report={"federated_stage":stage,"host":host,"status":"unavailable",
            "error_type":type(error).__name__}
    if isinstance(error,CatalogueStageError):
        report["failure_stage"]=error.stage
        error=error.cause
        report["error_type"]=type(error).__name__
        if report["failure_stage"]=="robots_parse":
            known={"invalid robots":"invalid_body","not robots text":"non_robots_body",
                   "unsupported crawl delay":"unsupported_crawl_delay",
                   "unsupported robots rule":"unsupported_rule","too many robots rules":"too_many_rules"}
            report["failure_reason"]="invalid_utf8" if isinstance(error,UnicodeError) else known.get(str(error),"unknown_parse_error")
    if isinstance(error,PublisherHTTPError):
        report["http_status"]=error.status
    print(json.dumps(report),flush=True)


def paginated(payload):
    if (not isinstance(payload,dict) or not isinstance(payload.get("data"),list)
            or type(payload.get("total")) is not int or payload["total"]<0):
        raise ValueError("invalid paginated catalogue response")
    return payload


def directory_page(payload,offset):
    # Host directories may return a complete list, whereas /videos is paginated.
    # Bound the received list and page locally if the service ignores pagination.
    if isinstance(payload,dict) and isinstance(payload.get("hosts"),list):
        rows=payload["hosts"]
        total=len(rows)
        complete=True
    elif isinstance(payload,list):
        rows=payload
        total=len(rows)
        complete=True
    else:
        payload=paginated(payload)
        rows,total=payload["data"],payload["total"]
        complete=len(rows)==total
    if len(rows)>10000 or total<len(rows):
        raise ValueError("invalid directory bounds")
    if complete:
        if offset>=len(rows):
            offset=0
        rows=rows[offset:offset+DIRECTORY_PAGE]
    elif len(rows)>DIRECTORY_PAGE:
        raise ValueError("inconsistent directory page")
    next_offset=offset+len(rows) if rows and offset+len(rows)<total else 0
    return rows,total,next_offset


def public_json(origin,path,*,fetcher=fetch,sleep=time.sleep):
    try:
        robots=fetcher(origin+"/robots.txt",origin,MAX_ROBOTS)
    except (OSError,ValueError,EOFError,HTTPException) as exc:
        raise CatalogueStageError("robots_fetch",exc) from None
    try:
        allowed,_,delay=robots_policy(robots)
    except ValueError as exc:
        raise CatalogueStageError("robots_parse",exc) from None
    url=origin+path
    if not allowed(url):
        raise CatalogueStageError("robots_denied",CataloguePolicyDenied()) from None
    sleep(delay)
    try:
        raw=fetcher(url,origin,MAX_JSON,accept="application/json")
    except (OSError,ValueError,EOFError,HTTPException) as exc:
        raise CatalogueStageError("api_fetch",exc) from None
    try:
        payload=json.loads(raw)
    except (ValueError,UnicodeError) as exc:
        raise CatalogueStageError("json_decode",exc) from None
    if origin==DIRECTORY:
        return payload
    try:
        return paginated(payload)
    except ValueError as exc:
        raise CatalogueStageError("catalogue_shape",exc) from None


def host_name(value):
    if not isinstance(value,str) or len(value)>253 or any(not(c.isascii() and (c.isalnum() or c in ".-")) for c in value):
        return None
    value=value.lower()
    return value if public_url("https://"+value) and candidate_host("https://"+value)==value else None


def local_urls(host,items):
    out=[]
    for item in items:
        if not isinstance(item,dict) or item.get("isLocal") is not True or item.get("nsfw") is True:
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
    if path.stat().st_size>MAX_STATE_BYTES:
        raise ValueError("oversized federation checkpoint")
    state=json.loads(path.read_text())
    if (not isinstance(state.get("publishers"),dict)
            or not isinstance(state.get("pending"),list) or len(state["pending"])>MAX_PENDING
            or any(not isinstance(u,str) or not public_url(u) for u in state["pending"])):
        raise ValueError("invalid federation checkpoint")
    return state


def discover_catalogue(path,*,now=None,request=public_json,bootstrap_hosts=()):
    live_clock=now is None
    now=int(time.time()) if live_clock else now
    def finished_at():
        return int(time.time()) if live_clock else now
    path.parent.mkdir(parents=True,exist_ok=True)
    state=load(path)
    if state["pending"] or now<state["next_due"]:
        return state["pending"]
    if len(bootstrap_hosts)>HOSTS_PER_ROUND or any(host_name(h)!=h for h in bootstrap_hosts):
        raise ValueError("invalid bootstrap hosts")
    for host in bootstrap_hosts:
        state["publishers"].setdefault(host,{"offset":0,"next_due":0})
    # Discover hosts independently from per-publisher catalogue pagination.
    # Previously a directory outage prevented existing publishers from advancing.
    if now>=state.get("directory_due",0):
        offset=state["directory_offset"]
        try:
            directory=request(DIRECTORY,"/api/v1/instances/hosts?"+urlencode(
                {"start":offset,"count":DIRECTORY_PAGE}))
            try:
                rows,total,next_offset=directory_page(directory,offset)
            except ValueError as exc:
                raise CatalogueStageError("directory_shape",exc) from None
            hosts=list(dict.fromkeys(h for item in rows
                                     if (h:=host_name(item.get("host") if isinstance(item,dict) else item))))
            if rows and not hosts:
                raise CatalogueStageError("host_entries",ValueError())
            for host in hosts:
                state["publishers"].setdefault(host,{"offset":0,"next_due":0})
            state["directory_offset"]=next_offset
            state["directory_due"]=finished_at()+DIRECTORY_REFRESH
            state["directory_status"]="ok"
            print(json.dumps({"federated_stage":"directory","status":"ok",
                              "reported_total":total,"page_hosts":len(hosts),
                              "known_hosts":len(state["publishers"])}),flush=True)
        except (OSError,ValueError,EOFError,HTTPException) as exc:
            state["directory_due"]=finished_at()+DIRECTORY_REFRESH
            state["directory_status"]="unavailable"
            failure_report("directory",urlsplit(DIRECTORY).hostname,exc)
        atomic_write(path,json.dumps(state).encode())
    # Fair rotation over the persistent registry, not only the last directory page.
    due=sorted(((host,publisher) for host,publisher in state["publishers"].items()
                if now>=publisher["next_due"]),
               key=lambda pair:(pair[1].get("last_selected",0),pair[1]["next_due"],pair[0]))
    state["catalogue_attempted"]=0
    state["catalogue_completed"]=0
    # Distinct publisher origins can make progress independently. Keep www
    # aliases in the same scheduling group and retain the existing round cap.
    selected=[]
    groups=set()
    for host,publisher in due:
        group=host.removeprefix("www.")
        if group in groups:
            continue
        groups.add(group)
        selected.append((host,publisher["offset"]))
        if len(selected)>=HOSTS_PER_ROUND:
            break

    def fetch_page(item):
        host,start=item
        try:
            page=request("https://"+host,"/api/v1/videos?"+urlencode(
                {"start":start,"count":PAGE,"sort":"-publishedAt","isLocal":"true","nsfw":"false"}))
            if len(page["data"])>PAGE:
                raise ValueError("catalogue page exceeds budget")
            candidates=local_urls(host,page["data"])
            more=bool(page["data"]) and start+len(page["data"])<page["total"]
            return host,start,page,candidates,more,finished_at(),None
        except (OSError,ValueError,EOFError,HTTPException) as exc:
            return host,start,None,[],False,finished_at(),exc

    # Network work is concurrent; only this coordinator mutates and writes
    # the durable checkpoint. No additional requests per origin.
    with ThreadPoolExecutor(max_workers=HOSTS_PER_ROUND) as pool:
        for host,start,page,candidates,more,finished,error in pool.map(fetch_page,selected):
            publisher=state["publishers"][host]
            state["catalogue_attempted"]+=1
            publisher["last_selected"]=now
            if error is None:
                state["catalogue_completed"]+=1
                state["pending"]=list(dict.fromkeys([*state["pending"],*candidates]))
                publisher.update(offset=start+len(page["data"]) if more else 0,
                                 next_due=finished+(1800 if more else 86400),failures=0)
                print(json.dumps({"federated_stage":"catalogue","host":host,"status":"ok",
                                  "rows":len(page["data"]),"candidates":len(candidates),
                                  "next_offset":publisher["offset"]}),flush=True)
            else:
                failures=min(5,publisher.get("failures",0)+1)
                publisher.update(failures=failures,next_due=finished+min(86400,3600*2**(failures-1)))
                failure_report("catalogue",host,error)
            atomic_write(path,json.dumps(state).encode())
    state["pending"]=list(dict.fromkeys(state["pending"]))
    state["next_due"]=finished_at()+1800
    atomic_write(path,json.dumps(state).encode())
    return state["pending"]


def discover_with_bootstrap(path,**kwargs):
    """Seed the durable catalogue registry with independent public instances."""
    return discover_catalogue(path,bootstrap_hosts=PROBE_HOSTS,**kwargs)


def acknowledge_catalogue(path,accepted):
    if not path.exists() or not accepted:
        return
    state=load(path)
    state["pending"]=[u for u in state["pending"] if u not in accepted]
    atomic_write(path,json.dumps(state).encode())
