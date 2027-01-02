import io
import os
import unittest
from unittest.mock import Mock, MagicMock, patch

from PIL import Image, ImageDraw

from backend.mobster.custom_video_thumbnail import PREFIX, serve
from backend.mobster.public_thumbnail_representation import (
    PublicThumbnailRepresentations, prefers_webp,
)

ASSET = "11111111-1111-4111-8111-111111111111"


def jpeg_fixture():
    image = Image.new("RGB", (640, 360), (100, 150, 193))
    d = ImageDraw.Draw(image)
    for n in range(130):
        x, y = n * 53 % 600, n * 31 % 320
        d.rectangle((x, y, x + 24, y + 25), fill=(n * 17 % 256, n * 43 % 256, n * 73 % 256))
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=92)
    return output.getvalue()


class PublicThumbnailRepresentationTests(unittest.TestCase):
    def test_explicit_webp_no_wildcard_or_zero(self):
        self.assertTrue(prefers_webp("image/avif,image/webp,image/jpeg;q=0.9"))
        self.assertFalse(prefers_webp("image/*"))
        self.assertFalse(prefers_webp("image/webp;q=0,image/*"))
        self.assertFalse(prefers_webp("image/webp;q=0.3,image/jpeg;q=1"))
        self.assertFalse(prefers_webp("image/webp;q=broken"))
        self.assertFalse(prefers_webp("image/webp,image/webp;q=0"))

    def test_real_webp_is_smaller_and_picture_dimensions_preserved(self):
        source = jpeg_fixture()
        reps = PublicThumbnailRepresentations()
        output, mime = reps.select(source, "image/webp,image/jpeg;q=0.9")
        self.assertEqual(mime, "image/webp")
        self.assertLessEqual(len(output) * 5, len(source) * 4)
        with Image.open(io.BytesIO(output)) as image:
            self.assertEqual((image.format, image.size), ("WEBP", (640, 360)))
        self.assertEqual(reps.select(source, "image/jpeg"), (source, "image/jpeg"))
        self.assertEqual(reps.select(source, "image/webp"), (output, mime))
        self.assertEqual(reps.select(b"not an image", "image/webp"), (b"not an image", "image/jpeg"))

    def test_busy_encoder_falls_back_and_negative_cache_expires(self):
        now = [0]
        encoder = Mock(return_value=None)
        reps = PublicThumbnailRepresentations(clock=lambda: now[0], encoder=encoder)
        source = jpeg_fixture()
        self.assertTrue(reps._slots.acquire(blocking=False))
        self.assertTrue(reps._slots.acquire(blocking=False))
        self.assertEqual(reps.select(source, "image/webp"), (source, "image/jpeg"))
        encoder.assert_not_called()
        reps._slots.release()
        reps._slots.release()
        reps.select(source, "image/webp")
        reps.select(source, "image/webp")
        self.assertEqual(encoder.call_count, 1)
        now[0] = 60
        reps.select(source, "image/webp")
        self.assertEqual(encoder.call_count, 2)

    def test_route_only_negotiates_after_fresh_privacy_and_publication_checks(self):
        api = MagicMock()
        db = api.connection_factory.return_value.__enter__.return_value
        cur = db.cursor.return_value.__enter__.return_value
        source = jpeg_fixture()
        cur.fetchone.return_value = (source,)
        env = {"REQUEST_METHOD": "GET", "PATH_INFO": PREFIX + ASSET,
               "HTTP_ACCEPT": "image/webp,image/jpeg;q=0.9"}
        def request():
            captured = {}
            body = b"".join(serve(api, env, lambda status, headers: captured.update(
                status=status, headers=dict(headers))))
            return captured, body
        with patch("backend.mobster.private_media_gateway.protected_asset", return_value=False):
            with patch.dict(os.environ, {"MOBSTER_PUBLIC_THUMBNAIL_WEBP_ENABLED": "false"}):
                old, old_body = request()
                self.assertEqual(old_body, source)
                self.assertEqual(old["headers"]["Content-Type"], "image/jpeg")
            with patch.dict(os.environ, {"MOBSTER_PUBLIC_THUMBNAIL_WEBP_ENABLED": "true"}):
                new, new_body = request()
                self.assertEqual(new["headers"]["Content-Type"], "image/webp")
                self.assertEqual(new["headers"]["Vary"], "Accept")
                self.assertEqual(new["headers"]["Cache-Control"], "private, no-store")
                self.assertLess(len(new_body), len(source))
        # Even the warmed in-memory representation must not survive revocation.
        with patch.dict(os.environ, {"MOBSTER_PUBLIC_THUMBNAIL_WEBP_ENABLED": "true"}):
            with patch("backend.mobster.private_media_gateway.protected_asset", return_value=True):
                revoked, body = request()
                self.assertEqual(revoked["status"], "404 Not Found")
                self.assertEqual(body, b"")
            with patch("backend.mobster.private_media_gateway.protected_asset", return_value=False):
                cur.fetchone.return_value = None
                unpublished, body = request()
                self.assertEqual(unpublished["status"], "404 Not Found")
                self.assertEqual(body, b"")
