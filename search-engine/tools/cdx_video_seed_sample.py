"""Small dependency-free CDX URL sample for Termux smoke tests.

Explicit watch-page prefixes only, not a global scan or query-time provider.
Stop on rate limiting; no automatic retries, media downloads or DB writes.
For bulk global discovery use local columnar URL-index partitions.
"""
import argparse
import ipaddress
import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit, unquote
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

MAX_PREFIXES = 12
MAX_RESPONSE = 1024 * 1024
MAX_PREFIX_BYTES = 16 * 1024
MAX_PER_PREFIX = 50
WATCH = re.compile(r"/(?:watch|watch-online|video|videos|episode|episodes|shorts|reel|reels|talks|w)/[^/]+", re.I)
DOCUMENT = re.compile(r"/(?:wiki|blog|blogs|article|articles|news|forums|forum|posts|threads|signup|subscribe)(?:/|$)", re.I)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def safe_url(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048 or any(c.isspace() or ord(c)<32 or c=="\\" for c in value):
        return None
    try:
        p = urlsplit(value)
        host = p.hostname or ""
        if p.scheme!="https" or p.username is not None or p.password is not None or p.port not in (None,443) or p.fragment:
            return None
        if not re.fullmatch(r"[a-z0-9.-]+",host) or "." not in host or host.endswith((".", ".local", ".internal", ".localhost", ".test", ".invalid", ".onion")):
            return None
        try:
            ipaddress.ip_address(host)
            return None
        except ValueError:
            pass
        if not re.search(r"[a-z]",host.rsplit(".",1)[-1]):
            return None
        return p
    except ValueError:
        return None


def load_prefixes(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_PREFIX_BYTES+1)
    if len(raw)>MAX_PREFIX_BYTES:
        raise ValueError("prefix input too large")
    result = []
    for value in raw.decode("utf-8").splitlines():
        value=value.strip()
        if not value or value.startswith("#"):
            continue
        p=safe_url(value)
        if not p or p.query or not p.path.endswith("/") or not WATCH.search(p.path+"candidate") or DOCUMENT.search(p.path):
            raise ValueError("provide specific public video path prefixes ending in /")
        if value not in result:
            result.append(value)
        if len(result)>MAX_PREFIXES:
            raise ValueError("too many prefixes for a small CDX smoke test")
    if not result:
        raise ValueError("no prefixes")
    return result


def extract(raw, prefix, cap):
    if len(raw)>MAX_RESPONSE:
        raise ValueError("CDX response too large")
    base=safe_url(prefix)
    if not base or not 1<=cap<=MAX_PER_PREFIX:
        raise ValueError("invalid prefix or limit")
    result=[]
    seen=set()
    for line in raw.splitlines():
        try:
            item=json.loads(line)
            if not isinstance(item,dict) or str(item.get("status"))!="200" or item.get("mime")!="text/html":
                continue
            url=item.get("url")
            p=safe_url(url)
            if not p or p.hostname!=base.hostname or not p.path.startswith(base.path):
                continue
            path=unquote(p.path)
            if DOCUMENT.search(path) or not WATCH.search(path) or path.lower().endswith((".mp4",".m3u8",".mpd",".pdf",".webm")):
                continue
            if url not in seen:
                seen.add(url)
                result.append(url)
            if len(result)>=cap:
                break
        except (ValueError,TypeError):
            continue
    return result


def sample(crawl, prefixes, cap, *, opener=None, sleep=time.sleep):
    if not re.fullmatch(r"CC-MAIN-\d{4}-\d{2}",crawl) or not 1<=len(prefixes)<=MAX_PREFIXES or not 1<=cap<=MAX_PER_PREFIX:
        raise ValueError("invalid sample bounds")
    client=opener or build_opener(ProxyHandler({}),NoRedirect())
    batches=[]
    failures=[]
    stopped=False
    for i,prefix in enumerate(prefixes):
        if i:
            sleep(3)
        params=[("url",prefix),("matchType","prefix"),("output","json"),
                ("filter","=status:200"),("filter","=mime:text/html"),
                ("fl","url,status,mime"),("limit",str(cap))]
        request=Request("https://index.commoncrawl.org/"+crawl+"-index?"+urlencode(params),
                        headers={"User-Agent":"MobsterIndexSmoke/1.0","Accept":"application/json"})
        try:
            with client.open(request,timeout=15) as response:
                raw=response.read(MAX_RESPONSE+1)
            batches.append(extract(raw,prefix,cap))
        except HTTPError as exc:
            with exc:
                if exc.code==404:
                    batches.append([])
                    continue
                failures.append({"prefix":prefix,"status":exc.code})
                if exc.code in (429,503):
                    stopped=True
                    break
        except (OSError,ValueError):
            failures.append({"prefix":prefix,"status":"unavailable"})
    # Round robin so one prefix cannot dominate the front of the seed file.
    ordered=list(dict.fromkeys(batch[i] for i in range(cap) for batch in batches if i<len(batch)))
    return ordered, {"candidate_urls":len(ordered),"prefixes_attempted":len(batches)+len(failures),
                     "failed":failures,"stopped_on_rate_limit":stopped,
                     "indexed":False,"database_applied":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--crawl",required=True)
    p.add_argument("--prefixes",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--per-prefix",type=int,default=10)
    args=p.parse_args()
    if args.output.exists():
        p.error("output already exists")
    urls, report=sample(args.crawl,load_prefixes(args.prefixes),args.per_prefix)
    with args.output.open("x",encoding="utf-8") as stream:
        stream.writelines(url+"\n" for url in urls)
    print(json.dumps(report))
    if not urls:
        raise SystemExit(2)


if __name__=="__main__":
    main()
