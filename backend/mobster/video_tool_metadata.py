"""Supplemental offline yt-dlp metadata hints; not a search engine or download grant.

Only use authorized, already-exported metadata for publisher-permitted video
catalogues. This module does not execute yt-dlp, access cookies, request any
external URL, read media, or admit a document directly. The ordinary public
publisher verification queue remains the sole serving-admission authority.
"""
import argparse
import json
from pathlib import Path

from .video_discovery_urls import discovery_link_url, metadata_only_origin
from .video_watch import target

MAX_BYTES = 1024 * 1024
MAX_HINTS = 24


def parse_hints(raw):
    if not isinstance(raw,bytes) or len(raw)>MAX_BYTES:
        raise ValueError("metadata export size exceeds limit")
    data=json.loads(raw)
    if not isinstance(data,dict):
        raise ValueError("invalid metadata export")
    entries=data.get("entries")
    if entries is None:
        entries=[data]
    if not isinstance(entries,list) or len(entries)>500:
        raise ValueError("invalid or oversized metadata catalogue")
    selected={}
    for entry in entries:
        if not isinstance(entry,dict):
            continue
        if entry.get("availability") not in (None,"public") or entry.get("is_live") is True:
            continue
        # Ignore formats, manifests, direct URLs, original_url, cookies,
        # request headers, descriptions and uploader identifiers entirely.
        raw_url=entry.get("webpage_url")
        if not isinstance(raw_url,str):
            continue
        url=discovery_link_url(raw_url)
        title=entry.get("title")
        if (not target(url) or not isinstance(title,str) or not title.strip()
                or any(ord(c)<32 for c in title)):
            continue
        selected.setdefault(url,title.strip()[:300])
        if len(selected)>=MAX_HINTS:
            break
    return selected


def schedule(connection, hints):
    from .video_crawl_runner import nominate_open_web, open_web_target
    from .video_frontier import enqueue, enqueue_metadata_only
    html=[url for url in hints if open_web_target(url)]
    meta=[url for url in hints if metadata_only_origin(url)]
    nominate_open_web(connection, html)
    return (enqueue(connection, html,0,hint_titles=hints)
            + enqueue_metadata_only(connection, meta,0,hint_titles=hints))


def main():
    parser=argparse.ArgumentParser(description="Validate authorized yt-dlp metadata hints; dry run by default")
    parser.add_argument("export",type=Path)
    parser.add_argument("--apply",action="store_true",
                        help="Enqueue for normal evidence verification on explicitly selected database")
    args=parser.parse_args()
    with args.export.open("rb") as file:
        hints=parse_hints(file.read(MAX_BYTES+1))
    if not args.apply:
        print("Eligible metadata hints:",len(hints),"(no network or writes)")
        return
    import os
    import psycopg
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        print("Queued for publisher evidence:",schedule(db,hints))


if __name__=="__main__":
    main()
