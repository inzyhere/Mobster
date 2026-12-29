"""Documented public Dailymotion catalogue; video metadata and source links only.

Unlike metasearch snippets, the public catalogue response supplies the video's
publisher identity, privacy/publication status, duration and thumbnail.
Honor HTTP shared-cache lifetime. No durable copy of API data, media fetch,
private key, playback grant or download URL.
"""
import json
import re
import time
from html.parser import HTMLParser
from urllib.parse import urlencode, urlsplit
from urllib.request import Request

from .video_search import row, duration_seconds, specific_video_metadata

HOST = "www.dailymotion.com"
ORIGIN = "https://" + HOST
API = "https://api.dailymotion.com/videos"
FIELDS = "description,duration,geoblocking,id,mode,password_protected,private,published,status,thumbnail_url,title,url"
LIMIT = 20
MAX_BYTES = 524288


class CatalogueBatch(list):
    """Only independently verified publisher results with a fixed expiry."""
    def __init__(self, values=(), expires_at=0):
        super().__init__(values)
        self.expires_at = expires_at


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
    def handle_data(self, data):
        self.parts.append(data)


def description(value):
    if not isinstance(value, str):
        return None
    parser = _Text()
    try:
        parser.feed(value[:4096])
        parser.close()
        return " ".join(" ".join(parser.parts).split()).encode("utf-8")[:1024].decode("utf-8", "ignore")
    except (ValueError, UnicodeError):
        return None


def ttl(headers):
    # Public response only; no personalized, cookie-dependent or stale cache.
    directives = [s.strip().lower() for s in headers.get("Cache-Control", "").split(",")]
    if ("public" not in directives or
            any(s.split("=",1)[0] in {"private","no-store","no-cache"} for s in directives)):
        return 0
    vary = {s.strip().lower() for s in headers.get("Vary", "").split(",") if s.strip()}
    if vary - {"x-dm-ssl", "accept-encoding"}:
        return 0
    max_age = [s.split("=", 1)[1] for s in directives if s.startswith("max-age=")]
    shared_age = [s.split("=",1)[1] for s in directives if s.startswith("s-maxage=")]
    if shared_age:
        if len(shared_age)!=1 or not shared_age[0].isdecimal() or len(shared_age[0])>9:
            return 0
        max_age = [str(min(int(max_age[0]),int(shared_age[0])))] if len(max_age)==1 and max_age[0].isdecimal() and len(max_age[0])<=9 else shared_age
    age = headers.get("Age", "0")
    if len(max_age) != 1 or not max_age[0].isdecimal() or not age.isdecimal():
        return 0
    if len(age)>9 or len(max_age[0])>9:
        return 0
    return max(0, min(120, int(max_age[0])-int(age)))


def parse_videos(data):
    if not isinstance(data, dict) or not isinstance(data.get("list"), list) or len(data["list"])>LIMIT:
        raise ValueError("invalid Dailymotion catalogue")
    results = {}
    for item in data["list"]:
        if not isinstance(item, dict):
            continue
        vid = item.get("id")
        if not isinstance(vid,str) or not re.fullmatch(r"x[a-z0-9]{5,15}",vid):
            continue
        watch = ORIGIN+"/video/"+vid
        if (item.get("url") != watch or item.get("private") is not False or
                item.get("password_protected") is not False or item.get("published") is not True or
                item.get("status") != "published" or item.get("mode") != "vod" or
                item.get("geoblocking") != ["allow"]):
            continue
        seconds = duration_seconds(item.get("duration"))
        hit = row(item.get("title"), watch, thumbnail=item.get("thumbnail_url"), duration=seconds,
                  provider="Dailymotion")
        if not hit or not seconds or not hit["thumbnail_url"]:
            continue
        thumb = urlsplit(hit["thumbnail_url"])
        if (not (thumb.hostname or "").endswith(".dmcdn.net") or thumb.query or
                not specific_video_metadata(hit["title"],watch,hit["thumbnail_url"])):
            continue
        if context := description(item.get("description")):
            hit["_publisher_description"] = context
        results[watch] = hit
    return list(results.values())


def search(phrase, *, opener=None):
    from .video_discovery_providers import _client, lookup_phrase
    if lookup_phrase(phrase) != phrase:
        return CatalogueBatch()
    params = {"fields":FIELDS, "limit":LIMIT, "password_protected":"false",
              "private":"false", "search":phrase, "sort":"relevance"}
    request = Request(API+"?"+urlencode(params), headers={
        "Accept":"application/json", "User-Agent":"MobsterVideoBot/1.0 (+https://search.mobster.online/)"})
    started = time.monotonic()
    with (opener or _client()).open(request,timeout=10) as response:
        lifetime = ttl(response.headers)
        raw = response.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("oversized Dailymotion catalogue")
    if not lifetime:
        return CatalogueBatch()
    return CatalogueBatch(parse_videos(json.loads(raw)), started+lifetime)
