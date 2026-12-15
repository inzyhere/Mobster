"""Bounded, metadata-free image normalization for comment-only uploads.

This is format validation, not a malware or content-moderation verdict.
"""
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 5 * 1024 * 1024
MAX_SIDE = 4096
MAX_FRAMES = 120
MAX_DECODED_PIXELS = 32_000_000
FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP", "image/gif": "GIF"}


def normalize_comment_image(data: bytes, mime: str) -> bytes:
    """Decode and re-encode approved formats; never copy source metadata."""
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES or mime not in FORMATS:
        raise ValueError("unsupported comment image")
    fmt = FORMATS[mime]
    try:
        with Image.open(BytesIO(data), formats=[fmt]) as image:
            width, height = image.size
            if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE):
                raise ValueError("comment image dimensions exceed limit")
            frames = []
            durations = []
            loop = image.info.get("loop")
            for index in range(MAX_FRAMES + 1):
                try:
                    image.seek(index)
                except EOFError:
                    break
                if index >= MAX_FRAMES or (index + 1) * width * height > MAX_DECODED_PIXELS:
                    raise ValueError("comment image animation exceeds limit")
                if index and fmt != "GIF":
                    raise ValueError("only GIF animation is supported")
                mode = "RGB" if fmt == "JPEG" else "RGBA"
                decoded = (ImageOps.exif_transpose(image) if fmt == "JPEG" else image).convert(mode)
                # New image objects do not inherit EXIF, XMP, ICC, comments or text chunks.
                clean = Image.new(mode, decoded.size)
                clean.paste(decoded)
                frames.append(clean)
                durations.append(int(image.info.get("duration", 100)))
            if not frames:
                raise ValueError("empty comment image")
            output = BytesIO()
            options = {}
            if fmt == "GIF":
                options.update(save_all=True, append_images=frames[1:], duration=durations,
                               disposal=2, optimize=False)
                if isinstance(loop, int) and 0 <= loop <= 65535:
                    options["loop"] = loop
            elif fmt == "JPEG":
                options.update(quality=90)
            elif fmt == "WEBP":
                options.update(lossless=True)
            frames[0].save(output, format=fmt, **options)
            result = output.getvalue()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError, OverflowError) as exc:
        raise ValueError("invalid comment image") from exc
    if not 0 < len(result) <= MAX_BYTES:
        raise ValueError("normalized comment image exceeds limit")
    return result
