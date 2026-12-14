import gzip
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from lightweight_video_discovery import block_records, extract_block, sample, acknowledge

class LightweightTests(unittest.TestCase):
    def test_complete_block_lines_only(self):
        raw=b"partial\norg,example)/ 20260101000000\tcdx-00001.gz\t100\t150\t1\npartial"
        self.assertEqual(block_records(raw),[("cdx-00001.gz",100,150)])
    def test_video_candidate_extraction_not_document_admission(self):
        def line(url):
            return b"key 20260101000000 "+json.dumps({"url":url,"status":"200","mime":"text/html"}).encode()
        payload=gzip.compress(b"\n".join([line("https://example.org/video/one"),
           line("https://example.org/blog/video/two"),line("https://other.org/watch/three")]))
        self.assertEqual(set(extract_block(payload)),{"https://example.org/video/one","https://other.org/watch/three"})
    def test_short_video_path_discovery_without_document_or_sensitive_leakage(self):
        urls=["https://media.example.org/v/conference-talk",
              "https://learn.example.org/math/fractions/v/adding-fractions",
              "https://example.org/blog/v/article",
              "https://adult.example.org/v/clip",
              "https://example.org/v/a"]
        metrics={}
        rows=[b"key timestamp "+json.dumps({"url":u,"status":"200","mime":"text/html"}).encode() for u in urls]
        self.assertEqual(set(extract_block(gzip.compress(b"\n".join(rows)),metrics=metrics)),set(urls[:2]))
        self.assertEqual(metrics["sensitive_candidate"],1)

    def test_stratified_sampling_and_durable_pending(self):
        with TemporaryDirectory() as tmp:
            calls=[]
            def read(client,path,offset,length,**kw):
                calls.append((path,offset))
                if path.endswith("cluster.idx"):
                    return b"partial\norg,example)/ 20260101000000\tcdx-00001.gz\t100\t150\t1\npartial",10000000
                return gzip.compress(b'key 20260101000000 {"url":"https://example.org/video/one","status":"200","mime":"text/html"}'),10000
            work=Path(tmp)
            urls=sample(work,"CC-MAIN-2026-47",now=100,read_range=read,sleep=lambda _:None)
            self.assertEqual(urls,["https://example.org/video/one"])
            self.assertEqual(len({offset for path,offset in calls if path.endswith("cluster.idx")}),5)
            n=len(calls)
            self.assertEqual(sample(work,"CC-MAIN-2026-47",now=5000,read_range=read),urls)
            self.assertEqual(len(calls),n)
            acknowledge(work,set(urls))
            self.assertEqual(json.loads((work/"cdx-sampling.json").read_text())["pending"],[])

    def test_record_metrics_and_retry_after(self):
        from urllib.error import HTTPError
        from lightweight_video_discovery import retry_delay
        metrics={}
        raw=gzip.compress(b'key 20260101000000 {"url":"https://example.org/video/one","status":"200","mime":"text/html"}')
        self.assertEqual(extract_block(raw,metrics=metrics),["https://example.org/video/one"])
        self.assertEqual(metrics["video_shaped"],1)
        self.assertEqual(metrics["raw_records"],1)
        error=HTTPError("https://data.commoncrawl.org/",503,"busy",{"Retry-After":"7200"},None)
        with error:
            self.assertEqual(retry_delay(error,100),7200)


    def test_targeted_prefix_filters_and_respects_backoff(self):
        import io
        from urllib.error import HTTPError
        from lightweight_video_discovery import targeted_sample
        class Client:
            def __init__(self):
                self.calls=[]
            def open(self,request,timeout):
                self.calls.append(request.full_url)
                if len(self.calls)>1:
                    raise HTTPError(request.full_url,503,"busy",{"Retry-After":"7200"},None)
                rows=[{"url":"https://framatube.org/w/abcdefghijklmnopqrstuv","status":"200","mime":"text/html"},
                      {"url":"https://other.org/video/one","status":"200","mime":"text/html"},
                      {"url":"https://framatube.org/blog/video/one","status":"200","mime":"text/html"}]
                return io.BytesIO("\n".join(map(json.dumps,rows)).encode())
        with TemporaryDirectory() as tmp:
            client=Client()
            work=Path(tmp)
            urls=targeted_sample(work,"CC-MAIN-2026-47",client=client,sleep=lambda _:None,now=100)
            self.assertEqual(urls,["https://framatube.org/w/abcdefghijklmnopqrstuv"])
            self.assertEqual(len(client.calls),2)
            state=json.loads((work/"cdx-sampling.json").read_text())
            self.assertEqual(state["next_due"],7300)
            self.assertEqual(state["status"],"deferred")
            self.assertEqual(state["record_metrics"]["wrong_host"],1)
            self.assertEqual(state["record_metrics"]["document_or_navigation"],1)


    def test_acknowledged_candidates_do_not_consume_future_sampling_budget(self):
        from lightweight_video_discovery import seed_digest
        with TemporaryDirectory() as tmp:
            work=Path(tmp)
            def read(client,path,offset,length,**kw):
                if path.endswith("cluster.idx"):
                    return b"partial\norg,example)/ 20260101000000\tcdx-00001.gz\t100\t150\t1\npartial",10000000
                records=[{"url":"https://example.org/video/"+str(i),"status":"200","mime":"text/html"} for i in range(12)]
                return gzip.compress(b"\n".join(b"key timestamp "+json.dumps(row).encode() for row in records)),10000
            options=dict(read_range=read,sleep=lambda _:None)
            first=sample(work,"CC-MAIN-2026-47",now=100,**options)
            self.assertEqual(len(first),8)
            acknowledge(work,set(first))
            state=json.loads((work/"cdx-sampling.json").read_text())
            self.assertEqual(set(state["recent_admitted"]),{seed_digest(url) for url in first})
            second=sample(work,"CC-MAIN-2026-47",now=2000,**options)
            self.assertEqual(len(second),4)
            self.assertFalse(set(first)&set(second))
