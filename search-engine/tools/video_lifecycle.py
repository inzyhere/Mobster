#!/usr/bin/env python3
"""Operator-run lifecycle: discover, crawl, validate, optionally project to rehearsal.

No scheduler is installed by this command. Default: one cycle, local files only.
"""
import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import shutil
import time
from urllib.parse import urlsplit

from discover_video_publishers import approved_hosts, atomic_write
from video_discovery_cycle import cycle
from video_ingestion import read_lines
from mobster.crawled_video_snapshot import directory_manifest, directory_batches, import_snapshot


def checked_database_url(expected_host):
    dsn=os.environ.get("MOBSTER_REHEARSAL_DATABASE_URL","")
    parsed=urlsplit(dsn)
    if (parsed.scheme not in ("postgresql","postgres") or not expected_host
            or parsed.hostname!=expected_host or not expected_host.endswith(".neon.tech")
            or not parsed.username or not parsed.password):
        raise ValueError("explicit matching rehearsal Neon endpoint required")
    # Endpoint selection is an operator responsibility, not a branch identity proof.
    return dsn


def publish(snapshot, approved, dsn, *, encoder=None, batches=2):
    from mobster.video_semantic_search import refresh_batch
    import psycopg
    manifest=directory_manifest(snapshot)
    now=datetime.now(timezone.utc)
    def checked():
        for batch in directory_batches(snapshot,manifest,now):
            if any(doc[3] not in approved for doc in batch):
                raise ValueError("snapshot has records outside reviewed scope")
            yield batch
    eligible=sum(len(batch) for batch in checked())
    if not eligible:
        return {"eligible":0,"database_applied":False,"embeddings_written":0}
    with psycopg.connect(dsn,connect_timeout=5) as db:
        with db.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='15000ms'")
        for batch in checked():
            import_snapshot(db,batch)
    written=0
    if encoder is not None:
        after=None
        for _ in range(batches):
            with psycopg.connect(dsn,connect_timeout=5) as db:
                with db.cursor() as cur:
                    cur.execute("SET LOCAL statement_timeout='15000ms'")
                result=refresh_batch(db,encoder,limit=8,after_key=after)
            written+=result["written"]
            after=result["next_after_key"]
            if after is None: break
    return {"eligible":eligible,"database_applied":True,"embeddings_written":written}


def lifecycle(binary,data,work,host_file,candidate_files,*,cycles=1,interval=900,
              pages=100,seconds=120,max_maps=2,dsn=None,encoder=None,
              run_cycle=cycle,run_publish=publish,sleep=time.sleep):
    if not 1<=cycles<=96 or not 300<=interval<=86400:
        raise ValueError("invalid cycle/interval bounds")
    if encoder is not None and not dsn:
        raise ValueError("embedding backfill requires explicit rehearsal publication")
    data,work=Path(data).resolve(),Path(work).resolve()
    if data==work or data in work.parents:
        raise ValueError("work must be outside crawler data")
    work.mkdir(parents=True,exist_ok=True)
    data.mkdir(parents=True,exist_ok=True)
    with (work/".lifecycle.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        last=None
        for n in range(cycles):
            if min(shutil.disk_usage(data).free,shutil.disk_usage(work).free)<512*1024**2:
                raise RuntimeError("disk reserve reached")
            hosts=approved_hosts(host_file)
            extra=[u for path in candidate_files for u in read_lines(path)]
            stage="discovery"
            try:
                result=run_cycle(binary,data,work,hosts,extra,max_maps=max_maps,pages=pages,seconds=seconds)
                publication={"database_applied":False,"embeddings_written":0}
                if dsn and result["latest_snapshot"]:
                    stage="publication"
                    snapshot=Path(result["latest_snapshot"]).resolve()
                    if snapshot.parent!=(work/"exports").resolve():
                        raise ValueError("unexpected snapshot location")
                    publication=run_publish(snapshot,set(hosts),dsn,encoder=encoder)
                last={"cycle":n+1,"status":"ok",**result,**publication}
            except (OSError, ValueError, RuntimeError) as exc:
                last={"cycle":n+1,"status":"error","stage":stage,"error_type":type(exc).__name__,
                      "database_applied":False if stage=="discovery" else None}
                atomic_write(work/"lifecycle-status.json",json.dumps(last).encode())
                print(json.dumps(last),flush=True)
                raise RuntimeError("lifecycle stopped; check stage status") from None
            atomic_write(work/"lifecycle-status.json",json.dumps(last).encode())
            print(json.dumps(last),flush=True)
            if n+1<cycles: sleep(interval)
        return last


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary",type=Path,required=True)
    p.add_argument("--data",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--approved-hosts",type=Path,required=True)
    p.add_argument("--candidates",type=Path,action="append",default=[])
    p.add_argument("--cycles",type=int,default=1)
    p.add_argument("--interval",type=int,default=900)
    p.add_argument("--pages",type=int,default=100)
    p.add_argument("--seconds",type=int,default=120)
    p.add_argument("--max-maps",type=int,default=2)
    p.add_argument("--apply-rehearsal",action="store_true")
    p.add_argument("--rehearsal-host")
    p.add_argument("--embeddings",action="store_true")
    args=p.parse_args()
    if len(args.candidates)>8: p.error("at most eight candidate files")
    if args.embeddings and not args.apply_rehearsal: p.error("embeddings require rehearsal publication")
    dsn=checked_database_url(args.rehearsal_host) if args.apply_rehearsal else None
    encoder=None
    if args.embeddings:
        from mobster.video_semantic_search import make_encoder
        encoder=make_encoder(os.environ["MOBSTER_E5_LOCAL_PATH"],os.environ["MOBSTER_E5_REVISION"])
    lifecycle(args.binary,args.data,args.work,args.approved_hosts,args.candidates,
              cycles=args.cycles,interval=args.interval,pages=args.pages,seconds=args.seconds,
              max_maps=args.max_maps,dsn=dsn,encoder=encoder)


if __name__=="__main__":
    main()
