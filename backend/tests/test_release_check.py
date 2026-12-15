import hashlib
import json
import unittest
from unittest.mock import patch

from backend.mobster.release_check import probe_search
from backend.mobster.video_search import identity


class ReleaseSearchContractTests(unittest.TestCase):
    def probe(self, rows, *, more=False, cursor=None):
        payload={"query":"camera","page":0,"has_more":more,
                 "next_cursor":cursor,"results":rows}
        with patch("backend.mobster.release_check.build_opener") as opener:
            response=opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value=json.dumps(payload).encode()
            return probe_search("https://example.org","camera")

    def video(self, url="https://example.org/watch/one"):
        return {"title":"Camera tutorial","url":url,"content_type":"video",
                "playback_policy":"source_page_only",
                "video_id":hashlib.sha256(identity(url).encode()).hexdigest()}

    def test_valid_contract_does_not_claim_corpus_coverage(self):
        result=self.probe([self.video()],more=True,cursor="abc_123")
        self.assertTrue(result["contractReady"])
        self.assertEqual(result["resultCount"],1)
        self.assertFalse(result["coverageVerified"])

    def test_rejects_document_navigation_and_nonvideo(self):
        for row in (self.video("https://example.org/blog/camera"),
                    self.video("https://example.org/search?q=camera"),
                    dict(self.video(),content_type="web"),
                    dict(self.video(),playback_policy="download"),
                    dict(self.video(),video_id="invalid")):
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.probe([row])

    def test_rejects_canonical_duplicate_and_invalid_continuation(self):
        a=self.video("https://youtu.be/abcdefghijk")
        b=self.video("https://www.youtube.com/watch?v=abcdefghijk")
        for rows,more,cursor in (([a,b],False,None),([a],True,None),
                                 ([a],False,"abc"),([a],True,"bad token")):
            with self.assertRaises(ValueError):
                self.probe(rows,more=more,cursor=cursor)
