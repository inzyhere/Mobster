"""Optional operator-run ingestion from NASA's official public video catalogue.

Only metadata and original item-page links; no media retrieval or download
grant. Use the provider's published API and media usage guidelines.
"""
import argparse
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlencode,urlsplit
from urllib.request import build_opener,ProxyHandler

from .search_gateway import NoRedirect
from .video_index import parse_publisher_catalogue,import_documents
from .video_search import read_json,public_url

ENDPOINT="https://images-api.nasa.gov/search"
SOURCE="https://images.nasa.gov/"
PAGE_SIZE=50
MAX_PAGES=10


def catalogue(payload):
    if not isinstance(payload,dict) or not isinstance(payload.get("collection"),dict):
        raise ValueError("invalid NASA collection")
    collection=payload["collection"]
    items=collection.get("items")
    total=collection.get("metadata",{}).get("total_hits")
    if not isinstance(items,list) or len(items)>PAGE_SIZE or type(total) is not int or total<0:
        raise ValueError("invalid NASA page")
    records=[]
    for item in items:
        if not isinstance(item,dict): continue
        data=item.get("data")
        if not isinstance(data,list) or len(data)!=1 or not isinstance(data[0],dict): continue
        meta=data[0]
        if meta.get("media_type")!="video": continue
        key=meta.get("nasa_id")
        # Conservative identifier subset avoids ambiguous encoded path segments.
        if not isinstance(key,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,180}",key): continue
        title=meta.get("title")
        if not isinstance(title,str) or not title.strip(): continue
        links=item.get("links",[])
        if not isinstance(links,list): continue
        thumbnail=None
        for link in links:
            if not isinstance(link,dict) or link.get("rel")!="preview" or link.get("render")!="image": continue
            value=public_url(link.get("href"))
            if value and urlsplit(value).hostname=="images-assets.nasa.gov":
                thumbnail=value; break
        if not thumbnail: continue
        date=meta.get("date_created")
        record={"url":SOURCE+"details/"+key,"title":title,"thumbnail":thumbnail,
                "duration":0,"publishedAt":date if isinstance(date,str) else None}
        try:
            docs=parse_publisher_catalogue(json.dumps({"publisherSource":SOURCE,"records":[record]}).encode())
        except (ValueError,TypeError):
            continue
        records.extend(docs)
    return records,total,len(items)


def harvest(query,start_page=1,pages=1,*,opener=None,sleeper=time.sleep):
    if not isinstance(query,str) or not 2<=len(query.strip())<=100 or any(ord(c)<32 for c in query):
        raise ValueError("invalid operator topic")
    if type(start_page) is not int or not 1<=start_page<=100 or type(pages) is not int or not 1<=pages<=MAX_PAGES or start_page+pages>101:
        raise ValueError("invalid page budget")
    client=opener or build_opener(ProxyHandler({}),NoRedirect())
    documents={}
    next_page=start_page
    for page in range(start_page,start_page+pages):
        if page!=start_page: sleeper(2)
        url=ENDPOINT+"?"+urlencode({"q":query.strip(),"media_type":"video","page":page,"page_size":PAGE_SIZE})
        docs,total,count=catalogue(read_json(client,url))
        documents.update((d[0],d) for d in docs)
        next_page=page+1 if count and page*PAGE_SIZE<total and page<100 else None
        if next_page is None: break
    return list(documents.values()),next_page


def export_catalogue(documents,path):
    """Export normalized public metadata for an explicitly selected import target."""
    records=[]
    for _,url,source,host,title,thumbnail,duration,date,_,_ in documents:
        if source!=SOURCE or host!="images.nasa.gov":
            raise ValueError("unexpected catalogue provenance")
        records.append({"url":url,"title":title,"thumbnail":thumbnail,
                        "duration":duration or 0,"publishedAt":date.isoformat() if date else None})
    payload={"publisherSource":SOURCE,"records":records}
    raw=json.dumps(payload,ensure_ascii=False,indent=2).encode("utf-8")
    # Revalidate using the same admission contract before exporting.
    if len(parse_publisher_catalogue(raw))!=len(records):
        raise ValueError("invalid catalogue export")
    path=Path(path)
    with path.open("xb") as output:
        output.write(raw+b"\n")
    return len(records)


def main():
    parser=argparse.ArgumentParser(description="Import official NASA video catalogue metadata")
    parser.add_argument("--topic",required=True)
    parser.add_argument("--start-page",type=int,default=1)
    parser.add_argument("--pages",type=int,default=1)
    destination=parser.add_mutually_exclusive_group()
    destination.add_argument("--apply",action="store_true")
    destination.add_argument("--export",type=Path,help="Write public video metadata to a new JSON file; no database connection")
    args=parser.parse_args()
    docs,next_page=harvest(args.topic,args.start_page,args.pages)
    if args.apply:
        import psycopg
        with psycopg.connect(os.environ["DATABASE_URL"],connect_timeout=5) as db:
            import_documents(db,docs)
    if args.export is not None:
        export_catalogue(docs,args.export)
    print(json.dumps({"eligible":len(docs),"next_page":next_page,"applied":args.apply,
                      "exported":args.export is not None}))

if __name__=="__main__":
    main()
