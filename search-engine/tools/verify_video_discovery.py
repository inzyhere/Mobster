"""Standalone discovery-only smoke probe; no DB, Rust build or crawler state changes."""
import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from common_crawl_cdx_manifest import latest_collection
from common_crawl_index_sample import CRAWL
from federated_video_catalogue import discover_catalogue
from lightweight_video_discovery import sample
from video_ingestion import candidate_host


def probe(crawl,*,run_catalogue=discover_catalogue,run_cdx=sample,resolve=latest_collection):
    # No existing production/rehearsal state is read or modified.
    with TemporaryDirectory(prefix="mobster-discovery-probe-") as temp:
        root=Path(temp)
        def lane(name,action,path):
            began=time.monotonic()
            captured=io.StringIO()
            try:
                with redirect_stdout(captured):
                    urls=action()
                state=json.loads(path.read_text()) if path.exists() else {}
                # Only aggregate results and known diagnostic fields, not URL
                # lists, publisher names, raw exception text or credentials.
                diagnostics=[]
                for line in captured.getvalue().splitlines():
                    try:
                        row=json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(row,dict):
                        continue
                    safe={k:row[k] for k in (
                        "federated_stage","lightweight_cdx","status","error_type",
                        "http_status","reported_total","page_hosts","known_hosts",
                        "rows","candidates","next_offset","cursor","strata") if k in row}
                    if safe:
                        diagnostics.append(safe)
                result={"source":name,"status":"candidates_found" if urls else "no_candidates",
                        "candidate_count":len(urls),"publisher_count":len({candidate_host(u) for u in urls}),
                        "diagnostics":diagnostics}
                for key in ("directory_status","catalogue_attempted","catalogue_completed",
                            "windows_read","blocks_read","manifest_bytes","cursor"):
                    if key in state:
                        result[key]=state[key]
                if state.get("status") in ("deferred","no_valid_blocks") or state.get("directory_status")=="unavailable":
                    result["status"]="partial" if urls else "source_unavailable"
            except Exception as exc:
                result={"source":name,"status":"error","error_type":type(exc).__name__,
                        "candidate_count":0,"publisher_count":0}
            result["elapsed_seconds"]=round(time.monotonic()-began,2)
            return result
        catalogue_path=root/"federated.json"
        federation=lane("federated",lambda:run_catalogue(catalogue_path),catalogue_path)
        try:
            collection=resolve() if crawl=="latest" else crawl
            if not isinstance(collection,str) or not CRAWL.fullmatch(collection):
                raise ValueError("invalid collection")
        except Exception as exc:
            cdx={"source":"cdx","status":"error","error_type":type(exc).__name__,
                 "candidate_count":0,"publisher_count":0}
        else:
            cdx=lane("cdx",lambda:run_cdx(root/"cdx",collection),root/"cdx"/"cdx-sampling.json")
            cdx["collection"]=collection
        return {"federated":federation,"cdx":cdx,
                "both_sources_produced_candidates":all(x["candidate_count"]>0 for x in (federation,cdx)),
                "indexed":False,"database_applied":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crawl",default="latest")
    args=parser.parse_args()
    report=probe(args.crawl)
    print(json.dumps(report,indent=2))
    if not report["both_sources_produced_candidates"]:
        raise SystemExit(2)

if __name__=="__main__":
    main()
