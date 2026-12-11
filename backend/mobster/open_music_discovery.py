"""Bounded, read-only discovery of music indexed by Openverse.

Provider license claims are not independent proof of rights. Return source
pages and attribution, never import, proxy, sign or cache audio bytes.
"""
import json
import os
import threading
import time
import uuid
from collections import OrderedDict, deque
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

_ENDPOINT = "https://api.openverse.org/v1/audio/"
_LICENSES = frozenset({"by", "by-sa", "cc0", "pdm"})
_MAX_BYTES = 1024 * 1024
_CACHE = OrderedDict()
_CALLS = deque()
_LOCK = threading.Lock()


class OpenMusicUnavailable(Exception):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _https(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048:
        return None
    if any(ch.isspace() or ord(ch) < 32 for ch in value):
        return None
    try:
        parts = urlsplit(value)
        if (parts.scheme == "https" and parts.hostname and parts.username is None
                and parts.password is None and parts.port in (None, 443)):
            return value
    except ValueError:
        pass
    return None


def _text(value, limit):
    return value.strip()[:limit] if isinstance(value, str) else ""


def normalize_track(row):
    if not isinstance(row, dict) or row.get("category") != "music" or row.get("mature") is not False:
        return None
    license_code = _text(row.get("license"), 20).lower()
    if license_code not in _LICENSES:
        return None
    landing = _https(row.get("foreign_landing_url"))
    license_url = _https(row.get("license_url"))
    title = _text(row.get("title"), 300)
    creator = _text(row.get("creator"), 200)
    if not (landing and license_url and title and creator):
        return None
    license_parts = urlsplit(license_url)
    if license_parts.hostname not in {"creativecommons.org", "www.creativecommons.org"}:
        return None
    prefix = {"by": "/licenses/by/", "by-sa": "/licenses/by-sa/",
              "cc0": "/publicdomain/zero/", "pdm": "/publicdomain/mark/"}[license_code]
    if not license_parts.path.startswith(prefix):
        return None
    try:
        identity = str(uuid.UUID(str(row.get("id"))))
        duration = min(86400000, max(0, int(row.get("duration") or 0)))
    except (ValueError, TypeError, OverflowError):
        return None
    return {"id": identity, "title": title, "creator": creator, "durationMs": duration,
            "sourcePage": landing, "license": license_code, "licenseUrl": license_url,
            "source": _text(row.get("source"), 80), "attribution": _text(row.get("attribution"), 1000)}


def search_open_music(query, page=1):
    query = " ".join(query.split())
    if not 2 <= len(query) <= 100 or not 1 <= page <= 5:
        raise ValueError("query must be 2–100 characters; page must be 1–5")
    if os.environ.get("MOBSTER_OPEN_MUSIC_ENABLED", "true").lower() != "true":
        raise OpenMusicUnavailable()
    key = (query.casefold(), page)
    now = time.monotonic()
    with _LOCK:
        cached = _CACHE.get(key)
        if cached and now - cached[0] < 900:
            _CACHE.move_to_end(key)
            return cached[1]
        while _CALLS and now - _CALLS[0] >= 86400:
            _CALLS.popleft()
        # Conservative anonymous-provider budget per worker; aggregate limits
        # must be configured before horizontally scaling this optional route.
        if len(_CALLS) >= 60 or sum(now - t < 60 for t in _CALLS) >= 3:
            raise OpenMusicUnavailable()
        _CALLS.append(now)
    params = urlencode({"q": query, "category": "music", "page_size": 20,
                        "page": page, "license": "by,by-sa,cc0,pdm"})
    request = Request(_ENDPOINT + "?" + params, headers={"Accept": "application/json",
                                                       "User-Agent": "MobsterMusicDiscovery/1.0"})
    try:
        with build_opener(_NoRedirect()).open(request, timeout=6) as response:
            if response.headers.get_content_type() != "application/json":
                raise ValueError("invalid response type")
            raw = response.read(_MAX_BYTES + 1)
            if len(raw) > _MAX_BYTES:
                raise ValueError("oversized response")
        payload = json.loads(raw)
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise ValueError("invalid provider response")
        tracks = {}
        for row in payload["results"][:20]:
            track = normalize_track(row)
            if track:
                tracks.setdefault(track["id"], track)
        pages = int(payload.get("page_count") or 0)
        result = {"items": list(tracks.values()), "nextPage": page + 1 if page < min(5, pages) else None,
                  "provider": "Openverse", "licenseVerified": False}
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        raise OpenMusicUnavailable() from exc
    with _LOCK:
        _CACHE[key] = (time.monotonic(), result)
        _CACHE.move_to_end(key)
        while len(_CACHE) > 128:
            _CACHE.popitem(last=False)
    return result
