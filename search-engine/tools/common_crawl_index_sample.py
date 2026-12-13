"""Download a small, reproducible sample of public Common Crawl URL-index files.

No AWS account, remote SQL, WARC payloads or database writes.
"""
import argparse
import gzip
import json
import re
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

BASE = "https://data.commoncrawl.org/"
MAX_MANIFEST = 4 * 1024**2
MAX_EXPANDED = 8 * 1024**2
MIB = 1024**2
CRAWL = re.compile(r"CC-MAIN-\d{4}-\d{2}")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def paths_from_manifest(raw, crawl):
    if len(raw) > MAX_MANIFEST or not CRAWL.fullmatch(crawl):
        raise ValueError("invalid manifest")
    import io
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        expanded = stream.read(MAX_EXPANDED+1)
    if len(expanded)>MAX_EXPANDED:
        raise ValueError("expanded manifest too large")
    prefix=f"cc-index/table/cc-main/warc/crawl={crawl}/subset=warc/"
    pattern=re.compile(re.escape(prefix)+r"part-[A-Za-z0-9._-]+\.parquet")
    return sorted({line for line in expanded.decode("utf-8").splitlines()
                   if pattern.fullmatch(line) and ".." not in line})


def sample_paths(paths, count):
    if not 1<=count<=16 or len(paths)<count:
        raise ValueError("insufficient partitions or invalid sample count")
    # Spread samples over sorted partition IDs rather than the first domain range.
    return [paths[(2*i+1)*len(paths)//(2*count)] for i in range(count)]


def acquire(crawl, destination, count=1, max_mib=512, *, opener=None):
    if not CRAWL.fullmatch(crawl) or not 1<=max_mib<=2048 or not 1<=count<=16:
        raise ValueError("invalid download bounds")
    if destination.exists():
        raise ValueError("use a new destination directory")
    client=opener or build_opener(ProxyHandler({}),NoRedirect())
    def request(path, method="GET"):
        return client.open(Request(BASE+path,method=method,headers={
            "User-Agent":"MobsterIndexSample/1.0","Accept-Encoding":"identity"}),timeout=30)
    with request(f"crawl-data/{crawl}/cc-index-table.paths.gz") as response:
        raw=response.read(MAX_MANIFEST+1)
    selected=sample_paths(paths_from_manifest(raw,crawl),count)
    sizes=[]
    for path in selected:
        with request(path,"HEAD") as response:
            size=int(response.headers["Content-Length"])
        if size<=0:
            raise ValueError("missing partition size")
        sizes.append(size)
    if sum(sizes)>max_mib*MIB:
        raise ValueError("sample exceeds explicit download budget; choose fewer partitions")
    destination.mkdir(parents=True,exist_ok=False)
    records=[]
    for path,size in zip(selected,sizes):
        target=destination/Path(path).name
        temp=target.with_suffix(".partial")
        received=0
        try:
            with request(path) as response, temp.open("xb") as stream:
                if response.headers.get("Content-Encoding","identity")!="identity":
                    raise ValueError("unexpected transfer encoding")
                while True:
                    data=response.read(min(MIB,size-received+1))
                    if not data: break
                    received+=len(data)
                    if received>size: raise ValueError("partition exceeds declared length")
                    stream.write(data)
            if received!=size:
                raise ValueError("incomplete partition")
            with temp.open("rb") as stream:
                if stream.read(4)!=b"PAR1": raise ValueError("invalid parquet header")
                stream.seek(-4,2)
                if stream.read(4)!=b"PAR1": raise ValueError("invalid parquet footer")
            temp.rename(target)
        finally:
            if temp.exists(): temp.unlink()
        records.append({"file":target.name,"source":BASE+path,"bytes":size})
    report={"crawl":crawl,"partitions":records,"bytes":sum(sizes),"indexed":False}
    (destination/"sample.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crawl",required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--partitions",type=int,default=1)
    parser.add_argument("--max-mib",type=int,default=512)
    args=parser.parse_args()
    print(json.dumps(acquire(args.crawl,args.output,args.partitions,args.max_mib)))


if __name__=="__main__":
    main()
