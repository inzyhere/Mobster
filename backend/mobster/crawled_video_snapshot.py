"""Bridge trusted local Rust/Tantivy crawler snapshots to existing Neon serving index.

Operator-only, bounded and metadata-only. Does not fetch URLs or query providers.
Projection upserts retain real fetch timestamps; an export does not refresh a URL.
"""
import argparse
from datetime import datetime,timezone,timedelta
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from .video_index import MAX_XML,MAX_ROWS
from .video_search import public_url,document_page,identity,episode,row

def parse_snapshot(raw,now=None):
    if not isinstance(raw,bytes) or len(raw)>MAX_XML: raise ValueError("invalid snapshot size")
    data=json.loads(raw)
    if not isinstance(data,dict) or data.get("version")!=1 or data.get("kind")!="crawler_video_snapshot" or data.get("admission")!="primary-video-v1":
        raise ValueError("invalid snapshot format")
    records=data.get("records")
    if not isinstance(records,list) or len(records)>MAX_ROWS: raise ValueError("invalid records")
    now=now or datetime.now(timezone.utc)
    docs={}
    for record in records:
        if not isinstance(record,dict): continue
        url=public_url(record.get("url")); source=public_url(record.get("fetchedUrl"))
        if not url or document_page(url) or not source or urlsplit(url).hostname!=urlsplit(source).hostname: continue
        thumb=public_url(record.get("thumbnail"))
        stamp=record.get("observedAt")
        if not thumb or type(stamp) is not int: continue
        try:
            observed=datetime.fromtimestamp(stamp,timezone.utc)
        except (ValueError,OverflowError,OSError): continue
        if not now-timedelta(days=30)<=observed<=now: continue
        candidate=row(record.get("title"),url,thumbnail=thumb,duration=record.get("duration"),
            published=record.get("publishedAt"),provider="Mobster Index")
        if not candidate: continue
        date=None
        if candidate["published_at"]:
            try:
                date=datetime.fromisoformat(candidate["published_at"].replace("Z","+00:00"))
                if date.tzinfo is None: date=date.replace(tzinfo=timezone.utc)
            except ValueError: pass
        key=identity(url)
        if len(key)>2048: continue
        pair=episode(candidate["title"]) or (None,None)
        doc=(key,url,source,urlsplit(url).hostname,candidate["title"],thumb,
            int(candidate["duration"]) if candidate["duration"] else None,date,*pair,observed)
        previous=docs.get(key)
        if previous is None or previous[-1]<observed: docs[key]=doc
    return list(docs.values())

def import_snapshot(connection,docs):
    if not isinstance(docs,list) or len(docs)>MAX_ROWS: raise ValueError("invalid batch")
    with connection.cursor() as cur:
        cur.executemany("""INSERT INTO mobster_video_search_document
          (canonical_key,watch_url,publisher_sitemap,domain,title,thumbnail_url,duration_seconds,published_at,
           season_number,episode_number,observed_at,admission_kind)
          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'primary_watch')
          ON CONFLICT(canonical_key) DO UPDATE SET watch_url=excluded.watch_url,
            publisher_sitemap=excluded.publisher_sitemap,title=excluded.title,
            thumbnail_url=excluded.thumbnail_url,duration_seconds=excluded.duration_seconds,
            published_at=excluded.published_at,admission_kind=excluded.admission_kind,season_number=excluded.season_number,
            episode_number=excluded.episode_number,observed_at=excluded.observed_at
          WHERE mobster_video_search_document.domain=excluded.domain
            AND mobster_video_search_document.observed_at<=excluded.observed_at""",docs)
    return len(docs)

def main():
    parser=argparse.ArgumentParser(description="Import independently crawled video metadata")
    parser.add_argument("snapshot",type=Path)
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    with args.snapshot.open("rb") as f: docs=parse_snapshot(f.read(MAX_XML+1))
    if args.apply:
        import psycopg
        with psycopg.connect(os.environ["DATABASE_URL"],connect_timeout=5) as db:
            import_snapshot(db,docs)
    print(json.dumps({"eligible":len(docs),"domains":len({d[3] for d in docs}),"applied":args.apply}))

if __name__=="__main__":
    main()
