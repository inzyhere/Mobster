"""Operator-run multi-provider video metadata collection.

This is separate from interactive search. Use reviewed public sources and
respect their terms before retaining metadata. No stream or file downloading,
new credentials, arbitrary network targets, or production writes by default.
"""
import argparse
import json
from pathlib import Path
import time
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler

from .search_gateway import NoRedirect
from .video_search import peertube_page, archive_page, identity, public_url, watch_page, duration_seconds
from .video_index import parse_publisher_catalogue, MAX_ROWS

PROVIDERS={"peertube":peertube_page,"archive":archive_page}
PAGE_SIZE=20
MAX_PAGES=5
MAX_TOPICS=8
MAX_RECORDS=MAX_TOPICS*MAX_PAGES*PAGE_SIZE*len(PROVIDERS)
TOPICS=("public domain film","animation","football","gaming","programming","cooking","documentary","music")


def harvest(topics,pages=2,*,providers=None,opener=None,sleeper=time.sleep):
    if not isinstance(topics,(list,tuple)) or not 1<=len(topics)<=MAX_TOPICS:
        raise ValueError("invalid topic budget")
    if type(pages) is not int or not 1<=pages<=MAX_PAGES:
        raise ValueError("invalid page budget")
    if any(not isinstance(t,str) or not 2<=len(t.strip())<=100 or any(ord(c)<32 for c in t) for t in topics):
        raise ValueError("invalid topic")
    sources=PROVIDERS if providers is None else providers
    if not sources or set(sources)-set(PROVIDERS): raise ValueError("invalid provider")
    client=opener or build_opener(ProxyHandler({}),NoRedirect())
    groups={}; reports=[]
    seen=set()
    for provider,fetch in sources.items():
        for topic in dict.fromkeys(t.strip() for t in topics):
            accepted=0; requests=0; failure=False; more=False
            for page in range(pages):
                if reports or requests: sleeper(2)
                requests+=1
                try:
                    rows,more=fetch(client,topic,page,PAGE_SIZE)
                    if not isinstance(rows,list) or len(rows)>PAGE_SIZE or type(more) is not bool:
                        raise ValueError("invalid provider page")
                except Exception:
                    failure=True
                    break
                for candidate in rows:
                    if not isinstance(candidate,dict) or candidate.get("content_type")!="video" or candidate.get("playback_policy")!="source_page_only":
                        continue
                    url=public_url(candidate.get("url")); thumb=public_url(candidate.get("thumbnail_url"))
                    if not watch_page(url) or not thumb: continue
                    host=urlsplit(url).hostname
                    if provider=="archive" and host!="archive.org": continue
                    source="https://"+host+"/"
                    key=identity(url)
                    if key in seen: continue
                    record={"url":url,"title":candidate.get("title"),"thumbnail":thumb,
                            "duration":duration_seconds(candidate.get("duration")),
                            "publishedAt":candidate.get("published_at")}
                    # Validate against the existing same-origin publisher importer.
                    try:
                        docs=parse_publisher_catalogue(json.dumps({"publisherSource":source,"records":[record]}).encode())
                    except (ValueError,TypeError):
                        # Some providers expose a year only. Preserve unknown
                        # publication dates rather than inventing day/month.
                        record["publishedAt"]=None
                        try:
                            docs=parse_publisher_catalogue(json.dumps({"publisherSource":source,"records":[record]}).encode())
                        except (ValueError,TypeError): continue
                    if len(docs)!=1: continue
                    seen.add(key)
                    groups.setdefault((provider,source),[]).append(record)
                    accepted+=1
                if not more: break
            reports.append({"provider":provider,"topic":topic,"requests":requests,
                            "accepted":accepted,"partial":failure,"has_more":more})
    bundles=[{"provider":provider,"catalogue":{"publisherSource":source,"records":records}}
             for (provider,source),records in sorted(groups.items())]
    return {"version":1,"bundles":bundles,"reports":reports}


def validate_bundle(payload):
    if not isinstance(payload,dict) or payload.get("version")!=1 or not isinstance(payload.get("bundles"),list):
        raise ValueError("invalid bundle")
    docs={}
    count=0
    for item in payload["bundles"]:
        if not isinstance(item,dict) or item.get("provider") not in PROVIDERS:
            raise ValueError("unknown provider provenance")
        cat=item["catalogue"]
        if item["provider"]=="archive" and cat.get("publisherSource")!="https://archive.org/":
            raise ValueError("invalid Archive provenance")
        rows=parse_publisher_catalogue(json.dumps(cat).encode())
        count+=len(cat["records"])
        if count>MAX_RECORDS: raise ValueError("bundle exceeds budget")
        for doc in rows: docs.setdefault(doc[0],doc)
    return list(docs.values())


def main():
    parser=argparse.ArgumentParser(description="Collect public video metadata for review")
    parser.add_argument("--topic",action="append")
    parser.add_argument("--pages",type=int,default=2)
    parser.add_argument("--export",type=Path,required=True)
    args=parser.parse_args()
    payload=harvest(args.topic or TOPICS,args.pages)
    docs=validate_bundle(payload)
    # No production connection or silent overwrite.
    with args.export.open("x",encoding="utf-8") as f:
        json.dump(payload,f,ensure_ascii=False,indent=2)
    print(json.dumps({"eligible":len(docs),"publisher_domains":len({d[3] for d in docs}),
        "reports":payload["reports"],"applied":False}))

if __name__=="__main__":
    main()
