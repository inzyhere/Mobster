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
