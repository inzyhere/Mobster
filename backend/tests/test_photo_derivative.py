import hashlib
import unittest
from io import BytesIO

from PIL import Image, ImageDraw, features
from backend.mobster.photo_derivative import webp_candidate


def encode(image, fmt, **kwargs):
    stream = BytesIO()
    image.save(stream, format=fmt, **kwargs)
    return stream.getvalue()


@unittest.skipUnless(features.check("webp"), "Pillow WebP codec required")
class PhotoDerivativeTests(unittest.TestCase):
    def test_candidate_is_bounded_metadata_free_and_source_bound(self):
        image = Image.new("RGB", (1280, 720))
        d = ImageDraw.Draw(image)
        for y in range(720):
            d.line((0, y, 1280, y), fill=(y % 256, y // 3, 150))
        source = encode(image, "JPEG", quality=95)
        digest = hashlib.sha256(source).hexdigest()
        candidate = webp_candidate(source, "image/jpeg", slot=640)
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate.source_sha256, digest)
        self.assertEqual(hashlib.sha256(source).hexdigest(), digest)
        self.assertEqual(candidate.sha256, hashlib.sha256(candidate.data).hexdigest())
        self.assertEqual((candidate.width, candidate.height), (640, 360))
        self.assertEqual(candidate.mime, "image/webp")
        self.assertLessEqual(len(candidate.data) * 5, len(source) * 4)
        with Image.open(BytesIO(candidate.data)) as decoded:
            self.assertEqual(decoded.format, "WEBP")
            self.assertFalse(decoded.info.get("exif"))

    def test_static_alpha_and_exif_orientation(self):
        image = Image.new("RGBA", (640, 320), (60, 120, 180, 128))
        source = encode(image, "PNG", compress_level=0)
        candidate = webp_candidate(source, "image/png", slot=640)
        self.assertIsNotNone(candidate)
        with Image.open(BytesIO(candidate.data)) as decoded:
            self.assertEqual(decoded.convert("RGBA").tobytes(), image.tobytes())
        photo = Image.new("RGB", (640, 320), (40, 90, 180))
        exif = Image.Exif(); exif[274] = 6
        rotated = webp_candidate(encode(photo, "JPEG", exif=exif, quality=95), "image/jpeg", slot=320)
        self.assertIsNotNone(rotated)
        self.assertEqual((rotated.width, rotated.height), (160, 320))

    def test_animation_unsupported_mime_corruption_and_tiny_original_fall_back(self):
        image = Image.new("RGBA", (40, 40), (255, 0, 0, 255))
        other = Image.new("RGBA", (40, 40), (0, 0, 255, 255))
        animated = encode(image, "WEBP", save_all=True, append_images=[other], duration=80, loop=0)
        self.assertIsNone(webp_candidate(animated, "image/webp", slot=320))
        self.assertIsNone(webp_candidate(b"not image", "image/jpeg", slot=320))
        self.assertIsNone(webp_candidate(encode(image, "GIF"), "image/gif", slot=320))
        original = encode(image, "WEBP", lossless=True)
        self.assertIsNone(webp_candidate(original, "image/webp", slot=320))
        with self.assertRaises(ValueError):
            webp_candidate(original, "image/webp", slot=100000)
