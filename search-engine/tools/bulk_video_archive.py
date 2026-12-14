#!/usr/bin/env python3
"""Build a bounded WARC manifest from local Common Crawl Parquet and reuse the Rust importer.

Archive data is isolated from the live index. Exported archive URLs are discovery
candidates only, never automatically published as current playable results.
"""
import argparse
import csv
import io
import json
from pathlib import Path
import shutil
import subprocess
import time
import re
from urllib.parse import urlsplit, unquote

from open_web_video_seeds import DOCUMENT, SENSITIVE, WATCH, SETTINGS, sql_literal
from video_ingestion import candidate_host, is_navigation
from common_crawl_cdx_manifest import parse_cdx_line
from discover_video_publishers import atomic_write
from mobster.video_search import public_url, document_page, specific_video_metadata

MIB = 1024**2
QUERY = """
WITH captures AS (
    SELECT url, lower(url_host_registered_domain) AS domain,
           warc_filename AS filename, warc_record_offset AS offset_bytes,
           warc_record_length AS length_bytes,
           row_number() OVER (PARTITION BY url ORDER BY fetch_time DESC NULLS LAST,
               warc_filename,warc_record_offset) AS version
    FROM read_parquet(?)
    WHERE fetch_status=200 AND content_mime_type='text/html'
      AND url_protocol='https' AND url_host_registered_domain IS NOT NULL
      AND length(url) BETWEEN 1 AND 2048
      AND warc_record_offset>=0 AND warc_record_length BETWEEN 1 AND 1048576
      AND NOT regexp_matches(lower(url_path),?)
      AND NOT regexp_matches(lower(url_host_registered_domain || '/' || url_path),?)
      AND (regexp_matches(lower(url_path),?) OR
           (lower(url_path)='/watch' AND regexp_matches(coalesce(url_query,''),'(^|&)v=[A-Za-z0-9_-]+(&|$)')))
), balanced AS (
    SELECT *, row_number() OVER (PARTITION BY domain ORDER BY md5(url),url) AS slot
    FROM captures WHERE version=1
)
SELECT url,filename,offset_bytes AS "offset",length_bytes AS "length"
FROM balanced WHERE slot<=?
ORDER BY slot,md5(domain),domain,url LIMIT ?
"""


def build_manifest(paths, output, *, limit=500, per_domain=8, max_mib=64, run=subprocess.run):
    if not 1<=limit<=1000 or not 1<=per_domain<=50 or not 1<=max_mib<=256:
        raise ValueError("invalid manifest budget")
    if not 1<=len(paths)<=16 or any(not p.is_file() or p.suffix!=".parquet" for p in paths):
        raise ValueError("provide up to 16 local Parquet files")
    if sum(p.stat().st_size for p in paths)>2*1024**3:
        raise ValueError("local Parquet input exceeds 2 GiB")
    if output.exists():
        raise FileExistsError("manifest already exists; use the same immutable manifest to resume")
    binary=shutil.which("duckdb")
    if binary is None:
        raise RuntimeError("native DuckDB CLI required")
    params=[list(map(str,paths)),DOCUMENT,SENSITIVE,WATCH,per_domain,limit]
    parts=QUERY.split("?")
    if len(parts)!=len(params)+1:
        raise RuntimeError("SQL template mismatch")
    sql=parts[0]+"".join(sql_literal(v)+tail for v,tail in zip(params,parts[1:]))
    result=run([binary,"-batch","-bail","-csv","-header","-init","/dev/null",":memory:"],
               input=";\n".join(SETTINGS)+";\n"+sql+";\n",text=True,capture_output=True,check=True)
    reader=csv.DictReader(io.StringIO(result.stdout))
    if reader.fieldnames!=["url","filename","offset","length"]:
        raise ValueError("unexpected WARC reference columns")
    buffer=io.StringIO(newline="")
    writer=csv.writer(buffer,lineterminator="\n")
    writer.writerow(reader.fieldnames)
    seen=set()
    total=0
    domains=set()
    for item in reader:
        if None in item or None in item.values():
            raise ValueError("invalid DuckDB output row")
        ref=parse_cdx_line(json.dumps(item))
        if not ref:
            continue
        url,filename,offset,length=ref
        if (url in seen or not public_url(url) or document_page(url) or is_navigation(url)
                or re.search(DOCUMENT,unquote(urlsplit(url).path).lower())
                or re.search(SENSITIVE,(urlsplit(url).hostname+"/"+unquote(urlsplit(url).path)).lower())):
            continue
        if length>MIB or total+length>max_mib*MIB:
            continue
        seen.add(url)
        total+=length
        domains.add(candidate_host(url))
        writer.writerow(ref)
        if len(seen)>=limit:
            break
    if not seen:
        raise ValueError("no eligible archive references")
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open("x",encoding="utf-8",newline="") as stream:
        stream.write(buffer.getvalue())
    return {"references":len(seen),"hosts":len(domains),"compressed_bytes":total}


def archive_candidates(snapshot):
    # Rust generated this local snapshot using strict primary-video evidence.
    # Never use archive age as proof of current availability.
    manifest=json.loads((snapshot/"manifest.json").read_text())
    if (manifest.get("kind")!="crawler_video_snapshot_manifest"
            or manifest.get("admission")!="primary-video-v1"
            or type(manifest.get("shards")) is not int or not 0<=manifest["shards"]<=10000):
        raise ValueError("invalid archive snapshot")
    found={}
    for i in range(manifest["shards"]):
        path=snapshot/f"part-{i:06}.json"
        if path.stat().st_size>8*MIB:
            raise ValueError("oversized snapshot shard")
        part=json.loads(path.read_text())
        if part.get("admission")!="primary-video-v1":
            raise ValueError("invalid archive shard admission")
        for record in part["records"]:
            url=public_url(record.get("url"))
            thumb=public_url(record.get("thumbnail"))
            if (url and thumb and not document_page(url)
                    and specific_video_metadata(record.get("title"),url,thumb)):
                found[url]=None
            if len(found)>=10000:
                return list(found)
    return list(found)


def bootstrap(paths,work,binary,*,limit=120,per_domain=8,max_mib=24,manifest_only=False,allow_partial=False):
    """Reuse one immutable archive manifest; never write the live node."""
    import fcntl
    work=Path(work).resolve()
    work.mkdir(parents=True,exist_ok=True)
    if shutil.disk_usage(work).free<512*MIB:
        raise RuntimeError("512 MiB disk reserve required")
    with (work/".archive.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        manifest=work/"records.csv"
        seeds=work/"archive-video-seeds.txt"
        if not manifest.exists():
            report=build_manifest(paths,manifest,limit=limit,
                per_domain=per_domain,max_mib=max_mib)
            print(json.dumps(report),flush=True)
        if manifest_only:
            return []
        # A completed immutable manifest and atomic export can be reused.
        if seeds.is_file():
            from video_ingestion import read_lines
            return read_lines(seeds)
        data=work/"archive-node"
        progress=work/"archive-progress.json"
        partial=work/"archive-partial-seeds.txt"
        from video_ingestion import read_lines
        if allow_partial and progress.exists():
            state=json.loads(progress.read_text())
            if state.get("status")=="deferred" and time.time()<state["retry_at"]:
                print(json.dumps({"archive_status":"deferred","retry_at":state["retry_at"],
                                  "reason":"archive importer previously failed; continuing live discovery"}),flush=True)
                return read_lines(partial) if partial.exists() else []
        failed=False
        try:
            subprocess.run([str(binary),"common-crawl-import",str(manifest),str(data),"1000"],check=True)
            # The CSV header counts toward the Rust batch size.
            if limit==1000:
                subprocess.run([str(binary),"common-crawl-import",str(manifest),str(data),"1000"],check=True)
        except subprocess.CalledProcessError as exc:
            if not allow_partial:
                raise
            failed=True
            # Do not rewrite the immutable manifest or advance the Rust
            # checkpoint. Pause archive requests instead of hammering the
            # endpoint; let independent live discovery proceed.
            state={"status":"deferred","retry_at":int(time.time())+900,
                   "exit_code":exc.returncode}
            atomic_write(progress,json.dumps(state).encode())
            print(json.dumps({"archive_status":"deferred",**state}),flush=True)
        urls=[]
        if (data/"crawl.warc.gz").is_file() or not failed:
            snapshot=work/f"snapshot-{time.time_ns()}"
            subprocess.run([str(binary),"export-video-snapshot-dir",str(snapshot),str(data)],check=True)
            urls=archive_candidates(snapshot)
        target=partial if failed else seeds
        atomic_write(target,("".join(u+"\n" for u in urls)).encode())
        if not failed:
            atomic_write(progress,json.dumps({"status":"complete"}).encode())
        print(json.dumps({"archive_video_candidates":len(urls),"candidate_file":str(target),
            "archive_status":"deferred" if failed else "complete",
            "database_applied":False,"live_validation_required":True}),flush=True)
        return urls


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parquet",nargs="+",type=Path)
    parser.add_argument("--work",required=True,type=Path)
    parser.add_argument("--binary",required=True,type=Path)
    parser.add_argument("--limit",type=int,default=500)
    parser.add_argument("--per-domain",type=int,default=8)
    parser.add_argument("--max-mib",type=int,default=64)
    parser.add_argument("--manifest-only",action="store_true")
    args=parser.parse_args()
    bootstrap(args.parquet,args.work,args.binary,limit=args.limit,per_domain=args.per_domain,
              max_mib=args.max_mib,manifest_only=args.manifest_only)


if __name__=="__main__":
    main()
