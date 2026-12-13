"""Durable serving index for operator-imported publisher video sitemap metadata.

No arbitrary URL fetching, scraping, playback resolution or provider credentials.
The importer consumes a local sitemap retrieved by a trusted, policy-compliant
crawler/operator. Publisher claims remain source-page metadata, not availability
or rights guarantees. This uses the existing PostgreSQL database, not new hosting.
"""
import argparse
from datetime import datetime,timezone
import os
from pathlib import Path
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit
from .video_search import public_url,document_page,row,identity,episode,tokens,_EPISODE

MAX_XML=10*1024*1024
MAX_ROWS=5000
NS={"s":"http://www.sitemaps.org/schemas/sitemap/0.9",
    "v":"http://www.google.com/schemas/sitemap-video/1.1"}


def parse_sitemap(raw,sitemap_url):
    sitemap=public_url(sitemap_url)
    if not sitemap or not isinstance(raw,bytes) or len(raw)>MAX_XML:
        raise ValueError("invalid publisher sitemap")
    # Reject UTF-16 and other alternate XML encodings as well as DTD/entity
    # declarations; this importer accepts bounded UTF-8 XML only.
    decoded=raw.decode("utf-8-sig")
    if "\x00" in decoded or "<!DOCTYPE" in decoded.upper() or "<!ENTITY" in decoded.upper():
        raise ValueError("unsupported XML")
    root=ET.fromstring(decoded)
    if root.tag!="{"+NS["s"]+"}urlset":
        raise ValueError("expected publisher video URL set")
    host=urlsplit(sitemap).hostname
    documents={}
    for node in root.findall("s:url",NS):
        watch=public_url(node.findtext("s:loc",default="",namespaces=NS))
        if not watch or urlsplit(watch).hostname!=host or document_page(watch):
            continue
        videos=node.findall("v:video",NS)
        # Primary-purpose conservative admission: a single video per URL.
        if len(videos)!=1: continue
        v=videos[0]
        def field(name): return (v.findtext("v:"+name,default="",namespaces=NS) or "").strip()
        if not (public_url(field("content_loc")) or public_url(field("player_loc"))):
            continue
        if field("family_friendly").lower()=="no": continue
        thumb=public_url(field("thumbnail_loc"))
        if not thumb: continue
        candidate=row(field("title"),watch,thumbnail=thumb,duration=field("duration"),
            published=field("publication_date"),provider="Mobster Index")
        if not candidate: continue
        date=None
        if candidate["published_at"]:
            try:
                date=datetime.fromisoformat(candidate["published_at"].replace("Z","+00:00"))
                if date.tzinfo is None: date=date.replace(tzinfo=timezone.utc)
            except ValueError: date=None
        pair=episode(candidate["title"]) or (None,None)
        key=identity(watch)
        if len(key)>2048: continue
        documents[key]=(key,watch,sitemap,host,candidate["title"],thumb,
            int(candidate["duration"]) if candidate["duration"] else None,date,*pair)
        if len(documents)>MAX_ROWS: raise ValueError("sitemap exceeds import row limit")
    return list(documents.values())


def import_documents(connection,documents):
    if not isinstance(documents,list) or len(documents)>MAX_ROWS:
        raise ValueError("invalid import batch")
    with connection.cursor() as cur:
        cur.executemany("""INSERT INTO mobster_video_search_document
            (canonical_key,watch_url,publisher_sitemap,domain,title,thumbnail_url,
             duration_seconds,published_at,season_number,episode_number)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(canonical_key) DO UPDATE SET
              watch_url=excluded.watch_url,publisher_sitemap=excluded.publisher_sitemap,
              domain=excluded.domain,title=excluded.title,thumbnail_url=excluded.thumbnail_url,
              duration_seconds=excluded.duration_seconds,published_at=excluded.published_at,
              season_number=excluded.season_number,episode_number=excluded.episode_number,
              observed_at=now()
            WHERE mobster_video_search_document.domain=excluded.domain""",documents)
    return len(documents)


def search_index(connection,query,page,count):
    if type(page) is not int or not 0<=page<=100 or type(count) is not int or not 1<=count<=20:
        raise ValueError("invalid index page")
    terms=tokens(_EPISODE.sub(" ",query)) or tokens(query)
    if not terms: return [],False
    term=" ".join(terms[:24])
    season,number=episode(query) or (None,None)
    with connection.cursor() as cur:
        cur.execute("""SELECT title,watch_url,thumbnail_url,duration_seconds,published_at
            FROM mobster_video_search_document
            WHERE title_tokens @@ plainto_tsquery('simple',%s)
              AND observed_at >= now()-interval '30 days'
              AND (%s::integer IS NULL OR season_number IS NULL
                   OR (season_number=%s AND episode_number=%s))
            ORDER BY CASE WHEN season_number=%s AND episode_number=%s THEN 0 ELSE 1 END,
               ts_rank_cd(title_tokens,plainto_tsquery('simple',%s)) DESC,
               published_at DESC NULLS LAST,canonical_key
            LIMIT %s OFFSET %s""",(term,season,season,number,season,number,term,count+1,page*count))
        records=cur.fetchall()
    out=[]
    for title,url,thumb,duration,date in records[:count]:
        item=row(title,url,thumbnail=thumb,duration=duration,
            published=date.isoformat() if date else None,provider="Mobster Index")
        if item: out.append(item)
    return out,len(records)>count


def main():
    parser=argparse.ArgumentParser(description="Import a locally acquired publisher video sitemap")
    parser.add_argument("sitemap_file",type=Path)
    parser.add_argument("--publisher-sitemap-url",required=True)
    parser.add_argument("--apply",action="store_true",help="Write to the explicitly selected DATABASE_URL")
    args=parser.parse_args()
    with args.sitemap_file.open("rb") as f:
        docs=parse_sitemap(f.read(MAX_XML+1),args.publisher_sitemap_url)
    if not args.apply:
        print("Eligible metadata records:",len(docs),"(dry run; no writes)")
        return
    import psycopg
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        count=import_documents(db,docs)
    print("Processed metadata records:",count)

if __name__=="__main__":
    main()
