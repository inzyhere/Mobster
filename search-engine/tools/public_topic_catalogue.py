"""Default-on public catalogue coverage expansion; no user query forwarding."""
from email.utils import parsedate_to_datetime
from http.client import HTTPException
import json
from pathlib import Path
import re
import time
from urllib.parse import urlencode

from discover_video_publishers import atomic_write
from mobster.video_discovery_topics import TOPICS, priority_topics
from mobster.video_sitemap_crawler import fetch, robots_policy, MAX_ROBOTS, PublisherHTTPError

ORIGIN="https://archive.org"
PAGE_SIZE=30
MAX_PAGE=100
MAX_BYTES=512*1024
IDENTIFIER=re.compile(r"[A-Za-z0-9_.-]{1,180}")
MAX_CHECKPOINT=128*1024
PERIOD=1800


def item_url(identifier):
    if isinstance(identifier,str) and IDENTIFIER.fullmatch(identifier) and identifier not in {".",".."}:
        return ORIGIN+"/details/"+identifier
    return None


def request_page(topic,page,*,fetcher=fetch,sleep=time.sleep):
    if topic not in TOPICS or type(page) is not int or not 1<=page<=MAX_PAGE:
        raise ValueError("invalid public catalogue request")
    # All query terms are from the static reviewed vocabulary, not user text.
    # The official Archive search API returns metadata, not playback rights.
    params=[("q","mediatype:movies AND title:"+topic+" AND NOT access-restricted-item:true"),
            ("fl[]","identifier"),("fl[]","mediatype"),("sort[]","identifier asc"),
            ("rows",PAGE_SIZE),("page",page),("output","json")]
    url=ORIGIN+"/advancedsearch.php?"+urlencode(params,safe=":[]")
    allowed,_,delay=robots_policy(fetcher(ORIGIN+"/robots.txt",ORIGIN,MAX_ROBOTS))
    if not allowed(url):
        raise ValueError("catalogue robots denied")
    sleep(delay)
    payload=json.loads(fetcher(url,ORIGIN,MAX_BYTES,accept="application/json"))
    result=payload.get("response") if isinstance(payload,dict) else None
    if not isinstance(result,dict):
        raise ValueError("invalid public catalogue response")
    rows=result.get("docs")
    total=result.get("numFound")
    if not isinstance(rows,list) or len(rows)>PAGE_SIZE or type(total) is not int or total<0:
        raise ValueError("invalid public catalogue page")
    urls=[]
    for item in rows:
        if isinstance(item,dict) and item.get("mediatype")=="movies":
            candidate=item_url(item.get("identifier"))
            if candidate and allowed(candidate):
                urls.append(candidate)
    return list(dict.fromkeys(urls)),bool(rows) and page*PAGE_SIZE<total and page<MAX_PAGE


def load(path):
    if not path.exists():
        return {"sequence":0,"next_due":0,"failures":0,"topics":{},"pending":[]}
    if path.stat().st_size>MAX_CHECKPOINT:
        raise ValueError("oversized public catalogue checkpoint")
    state=json.loads(path.read_text())
    if (not isinstance(state,dict) or type(state.get("sequence")) is not int
            or type(state.get("next_due")) is not int or type(state.get("failures")) is not int
            or not isinstance(state.get("topics"),dict) or not set(state["topics"])<=set(TOPICS)
            or not isinstance(state.get("pending"),list) or len(state["pending"])>PAGE_SIZE):
        raise ValueError("invalid public catalogue checkpoint")
    for url in state["pending"]:
        if not isinstance(url,str) or not url.startswith(ORIGIN+"/details/") or item_url(url.rsplit("/",1)[-1])!=url:
            raise ValueError("invalid pending catalogue URL")
    for entry in state["topics"].values():
        if (not isinstance(entry,dict) or type(entry.get("page")) is not int
                or not 1<=entry["page"]<=MAX_PAGE or type(entry.get("selected")) is not int
                or type(entry.get("due")) is not int):
            raise ValueError("invalid topic checkpoint")
    return state


def prioritized(dsn):
    if not dsn:
        return []
    try:
        import psycopg
        with psycopg.connect(dsn,connect_timeout=5) as db:
            with db.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SET LOCAL statement_timeout='1000ms'")
            return priority_topics(db)
    except Exception:
        # Existing workers can expand their corpus before the new schema is deployed.
        return []


def retry_delay(error,failures,now):
    delay=min(86400,3600*2**min(4,max(0,failures-1)))
    if isinstance(error,PublisherHTTPError) and error.status in (401,403,429,503):
        delay=max(delay,86400)
        try:
            value=error.retry_after
            seconds=int(value) if value and value.isdigit() else int(parsedate_to_datetime(value).timestamp()-now)
            delay=max(delay,seconds)
        except (ValueError,TypeError,OverflowError,AttributeError):
            pass
    return delay


def discover_topics(path,*,dsn=None,now=None,request=request_page,priorities=prioritized):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    live_clock=now is None
    now=int(time.time()) if live_clock else now
    state=load(path)
    if state["pending"] or now<state["next_due"]:
        return state["pending"]
    for topic in TOPICS:
        state["topics"].setdefault(topic,{"page":1,"selected":0,"due":0})
    due=[t for t in TOPICS if state["topics"][t]["due"]<=now]
    if not due:
        return []
    # Alternate coverage priority and fair rotation. A popular topic cannot
    # starve the remaining public vocabulary; all sources are bounded.
    preferred=set(priorities(dsn)) & set(TOPICS) if state["sequence"]%2 else set()
    topic=min(due,key=lambda t:(bool(preferred) and t not in preferred,
                               state["topics"][t]["selected"],TOPICS.index(t)))
    entry=state["topics"][topic]
    try:
        urls,more=request(topic,entry["page"])
        if len(urls)>PAGE_SIZE or any(not isinstance(u,str) or item_url(u.rsplit("/",1)[-1])!=u for u in urls):
            raise ValueError("invalid catalogue candidate batch")
        finished=int(time.time()) if live_clock else now
        state["sequence"]+=1
        state["failures"]=0
        state["next_due"]=finished+PERIOD
        entry.update(page=entry["page"]+1 if more and entry["page"]<MAX_PAGE else 1,
                     selected=state["sequence"],due=0 if more and entry["page"]<MAX_PAGE else finished+86400)
        state["pending"]=list(dict.fromkeys(urls))
        status="ok"
    except (OSError,ValueError,EOFError,HTTPException) as exc:
        finished=int(time.time()) if live_clock else now
        state["failures"]+=1
        state["next_due"]=finished+retry_delay(exc,state["failures"],finished)
        status="unavailable"
    atomic_write(path,json.dumps(state).encode())
    print(json.dumps({"public_topic_catalogue":status,"candidates":len(state["pending"])}),flush=True)
    return state["pending"]


def acknowledge_topics(path,accepted):
    path=Path(path)
    if not path.exists() or not accepted:
        return
    state=load(path)
    pending=[url for url in state["pending"] if url not in accepted]
    if pending!=state["pending"]:
        state["pending"]=pending
        atomic_write(path,json.dumps(state).encode())
