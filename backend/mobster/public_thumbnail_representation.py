"""Bounded negotiated WebP for already-authorized public custom artwork.

Never look up or authorize an asset here; the caller must recheck the live
publication, privacy, and storage eligibility for every request before use.
Original JPEG remains unchanged and is the fallback. No derivative storage.
"""
from collections import OrderedDict
from hashlib import sha256
import re
from threading import BoundedSemaphore, Lock
import time

from .photo_derivative import webp_candidate

MAX_JPEG = 48 * 1024
MAX_ENTRIES = 32
MAX_CACHED_BYTES = 1024 * 1024
TTL = 60


def prefers_webp(header):
    if not isinstance(header, str) or len(header) > 1024:
        return False
    values = {}
    entries = header.split(",")
    if len(entries) > 16:
        return False
    for entry in entries:
        pieces = entry.lower().strip().split(";")
        mime = pieces[0].strip()
        if mime not in ("image/webp", "image/jpeg", "image/*", "*/*"):
            continue
        q = 1.0
        if len(pieces) > 1:
            match = re.fullmatch(r"\s*q\s*=\s*(0(?:\.\d{0,3})?|1(?:\.0{0,3})?)\s*",
                                 pieces[1]) if len(pieces) == 2 else None
            q = float(match.group(1)) if match else 0.0
        values[mime] = min(q, values.get(mime, 1.0))
    # Explicit support only; wildcards alone are not evidence of WebP support.
    webp = values.get("image/webp", 0)
    jpeg = values.get("image/jpeg", values.get("image/*", values.get("*/*", 0)))
    return webp > 0 and webp >= jpeg


class PublicThumbnailRepresentations:
    def __init__(self, *, clock=time.monotonic, encoder=webp_candidate):
        self.clock = clock
        self.encoder = encoder
        self._lock = Lock()
        self._slots = BoundedSemaphore(2)
        self._entries = OrderedDict()
        self._inflight = set()
        self._size = 0

    def _trim(self, now):
        for key, (expires, value) in list(self._entries.items()):
            if expires <= now:
                del self._entries[key]
                self._size -= len(value or b"")
        while len(self._entries) > MAX_ENTRIES or self._size > MAX_CACHED_BYTES:
            _, (_, value) = self._entries.popitem(last=False)
            self._size -= len(value or b"")

    def select(self, jpeg, accept):
        original = (jpeg, "image/jpeg")
        if not isinstance(jpeg, bytes) or not 0 < len(jpeg) <= MAX_JPEG or not prefers_webp(accept):
            return original
        key = sha256(jpeg).digest()
        with self._lock:
            self._trim(self.clock())
            if key in self._entries:
                _, value = self._entries[key]
                self._entries.move_to_end(key)
                return (value, "image/webp") if value else original
            # Never block request threads behind an encoder. Repeated work on
            # the same input is coalesced; busy requests keep the original.
            if key in self._inflight or not self._slots.acquire(blocking=False):
                return original
            self._inflight.add(key)
        value = None
        try:
            result = self.encoder(jpeg, "image/jpeg", slot=640)
            if (result is not None and result.source_sha256 == key.hex()
                    and result.mime == "image/webp" and 0 < len(result.data) <= MAX_JPEG
                    and len(result.data) * 5 <= len(jpeg) * 4
                    and sha256(result.data).hexdigest() == result.sha256):
                value = result.data
        except Exception:
            # Conversion is optional, never a reason to fail an image response.
            value = None
        finally:
            with self._lock:
                self._inflight.discard(key)
                self._entries[key] = (self.clock() + TTL, value)
                self._size += len(value or b"")
                self._trim(self.clock())
                self._slots.release()
        return (value, "image/webp") if value else original


public_thumbnail_representations = PublicThumbnailRepresentations()
