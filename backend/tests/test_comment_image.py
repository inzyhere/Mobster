from io import BytesIO
import unittest
from unittest.mock import patch

from PIL import Image, PngImagePlugin
from backend.mobster.comment_image import normalize_comment_image


def sample(fmt, **options):
    stream = BytesIO()
    Image.new("RGB", (24, 24), "red").save(stream, format=fmt, **options)
    return stream.getvalue()


class CommentImageTests(unittest.TestCase):
    def test_jpeg_metadata_removed(self):
        exif = Image.Exif()
        exif[270] = "private metadata"
        result = normalize_comment_image(sample("JPEG", exif=exif), "image/jpeg")
        with Image.open(BytesIO(result)) as image:
            self.assertFalse(image.getexif())
            self.assertEqual(image.size, (24, 24))

    def test_jpeg_orientation_preserved(self):
        exif = Image.Exif()
        exif[274] = 6
        source = BytesIO()
        Image.new("RGB", (24, 12), "red").save(source, format="JPEG", exif=exif)
        with Image.open(BytesIO(normalize_comment_image(source.getvalue(), "image/jpeg"))) as image:
            self.assertEqual(image.size, (12, 24))
            self.assertFalse(image.getexif())

    def test_png_text_removed(self):
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Comment", "private metadata")
        result = normalize_comment_image(sample("PNG", pnginfo=metadata), "image/png")
        with Image.open(BytesIO(result)) as image:
            self.assertNotIn("Comment", image.info)

    def test_gif_animation_and_timing_preserved_without_comment(self):
        source = sample("GIF", save_all=True, append_images=[Image.new("RGB", (24, 24), "blue")],
                        duration=[100, 200], loop=0, comment=b"private metadata")
        result = normalize_comment_image(source, "image/gif")
        with Image.open(BytesIO(result)) as image:
            self.assertEqual(image.n_frames, 2)
            self.assertEqual(image.info["loop"], 0)
            self.assertNotIn("comment", image.info)
            self.assertEqual(image.info["duration"], 100)
            image.seek(1)
            self.assertEqual(image.info["duration"], 200)

    def test_static_gif_and_webp(self):
        for fmt, mime in [("GIF", "image/gif"), ("WEBP", "image/webp")]:
            with Image.open(BytesIO(normalize_comment_image(sample(fmt), mime))) as image:
                self.assertEqual(image.format, fmt)
                self.assertEqual(image.size, (24, 24))

    def test_invalid_and_limits(self):
        for data, mime in [(b"not an image", "image/png"), (sample("PNG"), "image/jpeg"),
                           (b"x" * (5 * 1024 * 1024 + 1), "image/gif")]:
            with self.assertRaises(ValueError):
                normalize_comment_image(data, mime)
        with patch("backend.mobster.comment_image.MAX_SIDE", 10):
            with self.assertRaises(ValueError):
                normalize_comment_image(sample("PNG"), "image/png")
        with patch("backend.mobster.comment_image.MAX_DECODED_PIXELS", 100):
            with self.assertRaises(ValueError):
                normalize_comment_image(sample("PNG"), "image/png")
        with patch("backend.mobster.comment_image.MAX_FRAMES", 1):
            source = sample("GIF", save_all=True, append_images=[Image.new("RGB", (24, 24), "blue")])
            with self.assertRaises(ValueError):
                normalize_comment_image(source, "image/gif")
