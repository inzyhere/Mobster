import io
import json
import unittest
from urllib.error import HTTPError
from unittest.mock import Mock
from cdx_video_seed_sample import extract, sample


def record(url,status="200",mime="text/html"):
    return json.dumps({"url":url,"status":status,"mime":mime}).encode()


class CDXVideoSampleTests(unittest.TestCase):
    def test_prefix_and_document_filter(self):
        prefix="https://example.org/video/"
        good=prefix+"one"
        raw=b"\n".join([record(good),record(good),record(prefix+"blog/one"),
                       record("https://other.org/video/one"),record(prefix+"file.mp4"),
                       record(prefix+"two","404")])
        self.assertEqual(extract(raw,prefix,10),[good])

    def test_round_robin_and_rate_limit_stop(self):
        a="https://one.org/video/"
        b="https://two.org/talks/"
        c="https://three.org/w/"
        d="https://four.org/video/"
        opener=Mock()
        opener.open.side_effect=[io.BytesIO(b"\n".join([record(a+"1"),record(a+"2")])),
            io.BytesIO(record(b+"1")),HTTPError("https://index.commoncrawl.org",429,"slow",{},None)]
        urls,report=sample("CC-MAIN-2026-47",[a,b,c,d],5,opener=opener,sleep=lambda _:None)
        self.assertEqual(urls,[a+"1",b+"1",a+"2"])
        self.assertTrue(report["stopped_on_rate_limit"])
        self.assertEqual(opener.open.call_count,3)
        self.assertFalse(report["indexed"])
