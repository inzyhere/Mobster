import base64
import io
import os
import unittest
from unittest.mock import MagicMock, Mock, patch

from PIL import Image
from backend.mobster import custom_video_thumbnail as poster

ASSET = "11111111-1111-4111-8111-111111111111"
OWNER = "22222222-2222-4222-8222-222222222222"


def image(width=640, height=360, fmt="JPEG"):
    out = io.BytesIO()
    Image.new("RGB", (width,height), "red").save(out, format=fmt)
    return base64.b64encode(out.getvalue()).decode("ascii")


class CustomThumbnailTests(unittest.TestCase):
    def test_normalize_and_bound(self):
        result = poster.normalize(image())
        self.assertLessEqual(len(result), poster.MAX_OUTPUT)
        with Image.open(io.BytesIO(result)) as loaded:
            self.assertEqual(loaded.size, (640,360))
            self.assertEqual(loaded.format, "JPEG")
            self.assertFalse(loaded.getexif())

    def test_audio_cover_normalization_and_type_gate(self):
        with self.assertRaises(ValueError):
            poster.normalize(image(640,640))
        square=poster.normalize(image(640,640), allow_square=True)
        wide=poster.normalize(image())
        with Image.open(io.BytesIO(square)) as loaded:
            self.assertEqual(loaded.size,(640,640))
            self.assertFalse(loaded.getexif())
        poster.validate_shape(square,"audio/mpeg")
        poster.validate_shape(wide,"video/mp4")
        for art, mime in ((square,"video/mp4"),(wide,"audio/mpeg"),(square,"image/jpeg")):
            with self.assertRaises(ValueError):
                poster.validate_shape(art,mime)
        self.assertIn("c.media_type IN ('video','audio')",poster.GATE)

    def test_reject_invalid_untrusted_and_oversized(self):
        for value in ("https://external.example/file", "x"*50000, image(641,360),
                      image(640,480), image(fmt="PNG"), True):
            with self.subTest(value=str(value)[:20]), self.assertRaises(ValueError):
                poster.normalize(value)
        self.assertIsNone(poster.normalize(None))

    def test_storage_owner_and_draft_predicate(self):
        cur = Mock(rowcount=1)
        cur.fetchone.return_value = (0,0)
        poster.store(cur, ASSET, OWNER, poster.normalize(image()))
        insert = cur.execute.call_args_list[-2]
        self.assertIn("creator_account_id=%s", insert.args[0])
        self.assertIn("publication_state='draft'", insert.args[0])
        self.assertEqual(insert.args[1][1:], (ASSET,OWNER))
        cur.rowcount = 0
        with self.assertRaisesRegex(ValueError,"creator-owned"):
            poster.store(cur, ASSET, OWNER, b"bytes")

    def test_real_quota(self):
        cur = Mock()
        cur.fetchone.return_value = (poster.OWNER_LIMIT, 0)
        with self.assertRaisesRegex(ValueError,"capacity"):
            poster.store(cur,ASSET,OWNER,b"bytes")
        self.assertEqual(cur.execute.call_count,2)

    def test_delivery_rechecks_public_clearance(self):
        api = MagicMock()
        cur = api.connection_factory.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        env = {"PATH_INFO":poster.PREFIX+ASSET, "REQUEST_METHOD":"GET"}
        start = Mock()
        cur.fetchone.return_value = (b"sample",)
        cur.fetchall.side_effect=lambda: [(OWNER,)] if "FOR SHARE OF a" in cur.execute.call_args.args[0] else [(ASSET,)]
        self.assertEqual(poster.serve(api,env,start),[b"sample"])
        self.assertEqual(start.call_args.args[0],"200 OK")
        query = cur.execute.call_args.args[0]
        for gate in ("visibility='public'", "publication_state='published'", "rights_state='cleared'",
                     "moderation_state='approved'", "deleted_at IS NULL", "account_status='active'",
                     "l.state='healthy'"):
            self.assertIn(gate,query)
        cur.fetchone.return_value = None
        self.assertEqual(poster.serve(api,env,start),[b""])
        self.assertEqual(start.call_args.args[0],"404 Not Found")
        cur.fetchone.return_value = (b"sample",)
        cur.fetchall.side_effect=[[(OWNER,)],[]]
        self.assertEqual(poster.serve(api,env,start),[b""])
        self.assertEqual(start.call_args.args[0],"404 Not Found")
        env["REQUEST_METHOD"] = "POST"
        poster.serve(api,env,start)
        self.assertEqual(start.call_args.args[0],"405 Method Not Allowed")

    def test_configured_origin_only(self):
        db=MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value=(1,)
        with patch.dict(os.environ, {"MOBSTER_CUSTOM_THUMBNAIL_ORIGIN":"https://api.example"},clear=True):
            self.assertEqual(poster.url(db,ASSET),"https://api.example/v1"+poster.PREFIX+ASSET)
        with patch.dict(os.environ, {"MOBSTER_CUSTOM_THUMBNAIL_ORIGIN":"https://user@evil.example"},clear=True):
            self.assertIsNone(poster.url(db,ASSET))
