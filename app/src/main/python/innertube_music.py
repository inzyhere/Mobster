"""Anonymous YouTube Music metadata discovery; never resolves playback grants."""
import json
import re
import threading
import time
from collections import OrderedDict
from urllib.parse import urlsplit

_CACHE = OrderedDict()
_LOCK = threading.Lock()
_TTL = 120
_MAX_CACHE = 32
_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


def normalize_songs(rows, limit=12):
    output, seen = [], set()
    for row in rows:
        if not isinstance(row, dict) or row.get("resultType") != "song":
            continue
        video_id = row.get("videoId")
        title = str(row.get("title") or "").strip()[:300]
        if not isinstance(video_id, str) or not _ID.fullmatch(video_id) or not title or video_id in seen:
            continue
        artists = row.get("artists") or []
        artist = ", ".join(str(a.get("name") or "") for a in artists if isinstance(a, dict))[:200]
        thumbnails = row.get("thumbnails") or []
        thumbnail = ""
        for candidate in reversed(thumbnails):
            if not isinstance(candidate, dict):
                continue
            raw = str(candidate.get("url") or "")
            parsed = urlsplit(raw)
            if (parsed.scheme == "https" and parsed.hostname and
                    (parsed.hostname == "ytimg.com" or parsed.hostname.endswith(".ytimg.com") or
                     parsed.hostname == "googleusercontent.com" or parsed.hostname.endswith(".googleusercontent.com")) and
                    not parsed.username and not parsed.password):
                thumbnail = raw
                break
        seen.add(video_id)
        output.append({"id": video_id, "title": title, "artist": artist, "thumbnail": thumbnail,
                       "sourcePage": "https://music.youtube.com/watch?v=" + video_id,
                       "provider": "youtube_music", "playbackPolicy": "source_page_only"})
        if len(output) >= limit:
            break
    return output


def search_songs(query, limit=12):
    query = str(query or "").strip()
    limit = max(1, min(int(limit), 20))
    if not 2 <= len(query) <= 100:
        return json.dumps({"ok": True, "items": []})
    key = (query.casefold(), limit)
    with _LOCK:
        cached = _CACHE.get(key)
        if cached and time.monotonic() - cached[0] < _TTL:
            _CACHE.move_to_end(key)
            return cached[1]
    try:
        from ytmusicapi import YTMusic
        import requests
        class BoundedSession(requests.Session):
            def request(self, *args, **kwargs):
                kwargs["timeout"] = (3, 5)
                return super().request(*args, **kwargs)
        with BoundedSession() as session:
            client = YTMusic(auth=None, requests_session=session)
            rows = client.search(query, filter="songs", limit=limit)
        result = json.dumps({"ok": True, "items": normalize_songs(rows, limit)})
        with _LOCK:
            _CACHE[key] = (time.monotonic(), result)
            _CACHE.move_to_end(key)
            while len(_CACHE) > _MAX_CACHE:
                _CACHE.popitem(last=False)
        return result
    except Exception:
        # No account fallback, proxy rotation, challenge bypass or stream extraction.
        return json.dumps({"ok": False, "items": []})
