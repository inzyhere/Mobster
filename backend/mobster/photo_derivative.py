"""Offline, bounded WebP candidate for an already-authorized static photo.

No network, storage, publication or permission decisions here. A caller must
retain the original and independently bind the candidate to its source ACL,
checksum, retention and deletion lifecycle. None means keep the old variant.
"""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import math

from PIL import Image, ImageChops, ImageOps, ImageStat, UnidentifiedImageError, features

MAX_INPUT = 8 * 1024 * 1024
MAX_PIXELS = 16_000_000
MAX_SIDE = 8192
MAX_OUTPUT = 256 * 1024
SLOTS = frozenset((128, 320, 640, 960))
MEDIA = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
VERSION = "photo-webp-v1"


@dataclass(frozen=True)
class PhotoDerivative:
    source_sha256: str
    sha256: str
    data: bytes
    mime: str
    width: int
    height: int
    transform: str


def _psnr(expected, actual):
    rms = ImageStat.Stat(ImageChops.difference(expected, actual)).rms
    mse = sum(value * value for value in rms) / len(rms)
    return math.inf if mse == 0 else 10 * math.log10(255 * 255 / mse)


def webp_candidate(source: bytes, mime: str, *, slot: int) -> PhotoDerivative | None:
    """Return a smaller, verified static candidate or leave the original alone.

    Protect alpha and fine text with lossless PNG/transparent input; JPEG uses
    a fixed bounded lossy encode and a decoded PSNR floor. PSNR is a guard,
    not a substitute for visual/device quality evaluation. No upscaling.
    """
    if type(slot) is not int or slot not in SLOTS:
        raise ValueError("invalid photo derivative slot")
    if (not isinstance(source, bytes) or not 0 < len(source) <= MAX_INPUT or
            mime not in MEDIA or not features.check("webp")):
        return None
    try:
        with Image.open(BytesIO(source), formats=[MEDIA[mime]]) as image:
            if (not 0 < image.width <= MAX_SIDE or not 0 < image.height <= MAX_SIDE or
                    image.width * image.height > MAX_PIXELS or getattr(image, "n_frames", 1) != 1):
                return None
            # Reject color-managed inputs until an explicit conversion path is
            # validated; stripping their ICC profile could change appearance.
            if image.info.get("icc_profile") or image.mode not in ("RGB", "RGBA", "L", "LA", "P"):
                return None
            alpha = "A" in image.getbands() or "transparency" in image.info
            oriented = ImageOps.exif_transpose(image)
            oriented.thumbnail((slot, slot), Image.Resampling.LANCZOS)
            mode = "RGBA" if alpha else "RGB"
            decoded = oriented.convert(mode)
            clean = Image.new(mode, decoded.size)
            clean.paste(decoded)
            lossless = alpha or mime == "image/png"
            out = BytesIO()
            clean.save(out, format="WEBP", lossless=lossless, quality=82, method=3, exact=True)
            data = out.getvalue()
            # Compare to the actual whole source bytes, not a larger test
            # re-encode. Never add an equally large or worse derivative.
            if not 0 < len(data) <= MAX_OUTPUT or len(data) * 5 > len(source) * 4:
                return None
            with Image.open(BytesIO(data), formats=["WEBP"]) as candidate:
                if candidate.size != clean.size or getattr(candidate, "n_frames", 1) != 1:
                    return None
                if any(candidate.info.get(field) for field in ("icc_profile", "exif", "xmp")):
                    return None
                restored = candidate.convert(mode)
                if lossless:
                    if restored.tobytes() != clean.tobytes():
                        return None
                elif _psnr(clean, restored) < 30:
                    return None
            return PhotoDerivative(sha256(source).hexdigest(), sha256(data).hexdigest(), data,
                                   "image/webp", clean.width, clean.height, f"{VERSION}:{slot}")
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError, OverflowError):
        return None
