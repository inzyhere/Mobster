"""Contract tests for comment gallery submission; storage/SQL integration is separate."""
import base64
import unittest
import uuid

from backend.mobster.comment_gallery import _decode, MAX_REQUEST_BYTES
from backend.mobster.comment_image import MAX_BYTES


class GalleryRequestTests(unittest.TestCase):
    def setUp(self):
        self.payload = {"postId": str(uuid.uuid4()), "commentId": str(uuid.uuid4()),
                        "body": "  caption  ", "mimeType": "image/gif",
                        "data": base64.b64encode(b"GIF89a").decode("ascii")}

    def test_request_identity_canonicalizes_caption(self):
        first = _decode(self.payload)
        self.assertEqual(first[3], "caption")
        self.assertEqual(first[5], b"GIF89a")
        self.assertEqual(first[-1], _decode(dict(self.payload, body="caption"))[-1])
        self.assertNotEqual(first[-1], _decode(dict(self.payload, body="other"))[-1])
        self.assertNotEqual(first[-1], _decode(dict(self.payload, parentId=str(uuid.uuid4())))[-1])

    def test_attachment_only(self):
        self.assertEqual(_decode(dict(self.payload, body=""))[3], "")

    def test_rejects_unknown_fields_and_bad_payloads(self):
        for changes in ({"url": "https://example.com/a.gif"}, {"mimeType": "video/mp4"},
                        {"mimeType": []}, {"body": None}, {"body": "x"*2001},
                        {"data": "!!!"}, {"data": ""}, {"postId": "invalid"},
                        {"data": base64.b64encode(b"x"*(MAX_BYTES+1)).decode("ascii")}):
            with self.subTest(fields=list(changes)), self.assertRaises(ValueError):
                _decode(dict(self.payload, **changes))

    def test_request_limit_allows_base64_overhead(self):
        self.assertGreater(MAX_REQUEST_BYTES, MAX_BYTES * 4 / 3)
