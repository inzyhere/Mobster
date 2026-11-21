import json
import os
import re
import hashlib
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from html.parser import HTMLParser
import time
from urllib.parse import urlparse, urlencode, urlunparse, parse_qs
from xml.etree import ElementTree
from urllib.request import Request, urlopen
import threading
import yt_dlp
import recommendation_engine


VIDEO_PLATFORM_SEARCHES = [
    ("ytsearch", "YouTube", None),
    ("websearch", "Facebook", "facebook.com"),
    ("websearch", "Instagram", "instagram.com"),
    ("websearch", "TikTok", "tiktok.com"),
    ("websearch", "Vimeo", "vimeo.com"),
    ("websearch", "Dailymotion", "dailymotion.com"),
    ("websearch", "Reddit", "reddit.com"),
    ("websearch", "X", "x.com"),
    ("websearch", "Rumble", "rumble.com"),
    ("websearch", "Twitch", "twitch.tv"),
]

MUSIC_PLATFORM_SEARCHES = [
    ("ytsearch", "YouTube", None),
    ("scsearch", "SoundCloud", None),
    ("websearch", "SoundCloud", "soundcloud.com"),
    ("websearch", "Bandcamp", "bandcamp.com"),
]

PLATFORM_SEARCHES = VIDEO_PLATFORM_SEARCHES + [("scsearch", "SoundCloud", None)]

# Per-process circuit breaker: a broken search index should not be hit on every
# page/scroll. Cooldowns are short and self-healing; no platform is permanently
# disabled and every surface continues to fan out across independent platforms.
_PROVIDER_LOCK = threading.Lock()
_PROVIDER_HEALTH = {}
_PROVIDER_FAILURE_THRESHOLD = 2
_PROVIDER_BASE_COOLDOWN_SECONDS = 30.0
_PROVIDER_MAX_COOLDOWN_SECONDS = 300.0


def _provider_key(label, domain):
    return (str(label or "").lower(), str(domain or "native").lower())


def _provider_is_cooling_down(label, domain, now=None):
    now = time.monotonic() if now is None else now
    with _PROVIDER_LOCK:
        state = _PROVIDER_HEALTH.get(_provider_key(label, domain)) or {}
        return float(state.get("open_until", 0.0)) > now


def _record_provider_result(label, domain, success, now=None):
    now = time.monotonic() if now is None else now
    key = _provider_key(label, domain)
    with _PROVIDER_LOCK:
        state = _PROVIDER_HEALTH.setdefault(key, {"failures": 0, "open_until": 0.0})
        if success:
            state["failures"] = 0
            state["open_until"] = 0.0
            return
        failures = int(state.get("failures", 0)) + 1
        state["failures"] = failures
        if failures >= _PROVIDER_FAILURE_THRESHOLD:
            exponent = min(4, failures - _PROVIDER_FAILURE_THRESHOLD)
            cooldown = min(_PROVIDER_MAX_COOLDOWN_SECONDS,
                           _PROVIDER_BASE_COOLDOWN_SECONDS * (2 ** exponent))
            state["open_until"] = now + cooldown


def _platform_name(url, extractor="", fallback=""):
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    domains = [
        (("youtube.com", "youtu.be"), "YouTube"),
        (("instagram.com",), "Instagram"),
        (("facebook.com", "fb.watch"), "Facebook"),
        (("tiktok.com",), "TikTok"),
        (("vimeo.com",), "Vimeo"),
        (("dailymotion.com", "dai.ly"), "Dailymotion"),
        (("reddit.com", "redd.it"), "Reddit"),
        (("x.com", "twitter.com"), "X"),
        (("rumble.com",), "Rumble"),
        (("twitch.tv",), "Twitch"),
        (("soundcloud.com",), "SoundCloud"),
        (("bandcamp.com",), "Bandcamp"),
    ]
    for hosts, label in domains:
        if any(host == domain or host.endswith("." + domain) for domain in hosts):
            return label
    name = str(extractor or "").lower()
    if "youtube" in name:
        return "YouTube"
    return fallback or "Web video"


def _entry_thumbnail(entry, video_id, extractor):
    thumbnail = entry.get("thumbnail") or ""
    if not thumbnail:
        thumbnails = entry.get("thumbnails") or []
        if thumbnails:
            thumbnail = thumbnails[-1].get("url") or thumbnails[0].get("url") or ""
    if not thumbnail and "youtube" in str(extractor or "").lower() and video_id:
        thumbnail = "https://i.ytimg.com/vi/%s/hqdefault.jpg" % video_id
    return thumbnail



def _is_explicit_short_route(item):
    """Identify routes that explicitly represent Shorts/Reels, independent of duration."""
    url = str(item.get("url") or item.get("webpage_url") or "").lower()
    return "/shorts/" in url or "/reel/" in url


def _is_short_candidate(item):
    """Accept verified short-form routes; do not mistake short ordinary videos for Shorts."""
    duration = int(item.get("duration") or 0)
    if duration > 180:
        return False
    if _is_explicit_short_route(item):
        return True

    url = str(item.get("url") or item.get("webpage_url") or "").lower()
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    # YouTube watch URLs are not proof that a result is a Short. Only accept
    # explicit Shorts routes or metadata that positively identifies short form.
    if host in {"youtube.com", "m.youtube.com", "youtu.be"}:
        return bool(item.get("is_short") or item.get("shorts") or
                    item.get("isShort") or item.get("shorts_indicator"))

    # TikTok and other short-form networks have video URLs rather than a
    # separate /shorts/ route. Keep their short-duration results eligible.
    if host.endswith(("tiktok.com", "fb.watch", "facebook.com", "snapchat.com")):
        return duration == 0 or 0 < duration <= 180
    return False



class _PublicSearchParser(HTMLParser):
    """Collect video result links and any real preview image nested in the result."""
    def __init__(self):
        super().__init__()
        self.links = []
        self._href = None
        self._text = []
        self._thumbnail = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self._href = attrs.get("href")
            self._text = []
            self._thumbnail = ""
        elif tag == "img" and self._href is not None and not self._thumbnail:
            candidate = (attrs.get("data-src") or attrs.get("data-original") or
                         attrs.get("data-lazy-src") or attrs.get("src") or "")
            if not candidate and attrs.get("srcset"):
                candidate = attrs["srcset"].split(",")[0].strip().split(" ")[0]
            if candidate.startswith("//"):
                candidate = "https:" + candidate
            if candidate.startswith(("https://", "http://")):
                self._thumbnail = candidate

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join(" ".join(self._text).split()), self._thumbnail))
            self._href = None
            self._text = []
            self._thumbnail = ""


def _unwrap_search_url(candidate):
    """Unwrap common search-engine redirect URLs without trusting their host."""
    parsed = urlparse(candidate)
    query = parse_qs(parsed.query)
    for key in ("uddg", "q", "url"):
        target = query.get(key, [])
        if target and target[0].startswith(("http://", "https://")):
            return target[0]
    # Bing RSS sometimes encodes the destination as base64 after a1.
    encoded = query.get("u", [""])[0]
    if encoded.startswith("a1"):
        try:
            import base64
            decoded = base64.b64decode(encoded[2:] + "===").decode("utf-8", "ignore")
            if decoded.startswith(("http://", "https://")):
                return decoded
        except Exception:
            pass
    return candidate


def _is_video_page_url(label, domain, candidate):
    """Accept concrete public video/post routes only; reject channels and landing pages."""
    try:
        parsed = urlparse(candidate)
    except Exception:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    allowed_hosts = {
        "youtube.com": ("youtube.com", "youtu.be"),
        "facebook.com": ("facebook.com", "fb.watch"),
        "instagram.com": ("instagram.com",),
        "tiktok.com": ("tiktok.com",),
        "vimeo.com": ("vimeo.com",),
        "dailymotion.com": ("dailymotion.com", "dai.ly"),
        "reddit.com": ("reddit.com", "redd.it"),
        "x.com": ("x.com", "twitter.com"),
        "rumble.com": ("rumble.com",),
        "twitch.tv": ("twitch.tv",),
    }.get(domain, (domain,))
    if not any(host == item or host.endswith("." + item) for item in allowed_hosts):
        return False
    path = parsed.path.rstrip("/").lower()
    segments = [part for part in path.split("/") if part]
    query = parse_qs(parsed.query)
    if domain == "youtube.com":
        return ((path == "/watch" and bool(query.get("v"))) or
                (len(segments) == 2 and segments[0] == "shorts" and bool(segments[1])) or
                (host == "youtu.be" and len(segments) == 1))
    if domain == "facebook.com":
        return (host == "fb.watch" and len(segments) >= 1) or (
            (path == "/watch" and bool(query.get("v"))) or any(
                len(segments) >= count and segments[0] == prefix
                for prefix, count in (("reel", 2), ("videos", 2))
            ) or (len(segments) >= 2 and segments[0] == "watch")
        )
    if domain == "instagram.com":
        return len(segments) >= 2 and segments[0] in ("reel", "tv")
    if domain == "tiktok.com":
        return len(segments) >= 3 and segments[0].startswith("@") and segments[1] == "video" and segments[2].isdigit()
    if domain == "vimeo.com":
        return bool(segments) and segments[-1].isdigit()
    if domain == "dailymotion.com":
        return (host == "dai.ly" and len(segments) == 1) or (
            len(segments) >= 2 and segments[0] == "video"
        )
    if domain == "reddit.com":
        return len(segments) >= 3 and segments[0] in ("r", "user") and segments[1] and segments[2] == "comments"
    if domain == "x.com":
        return "status" in segments and segments[-1].isdigit()
    if domain == "rumble.com":
        return (len(segments) >= 1 and
                (segments[0] in ("v", "embed") and len(segments) >= 2 or
                 (segments[0].startswith("v") and len(segments[0]) > 1)))
    if domain == "twitch.tv":
        return (len(segments) >= 2 and segments[0] == "videos" and segments[1].isdigit()) or (
            len(segments) >= 2 and segments[0] == "clip"
        ) or (host == "clips.twitch.tv" and len(segments) == 1)
    return False


def _parse_public_search_results(html, label, domain, limit):
    parser = _PublicSearchParser()
    parser.feed(html or "")
    rows, seen = [], set()
    for href, title, thumbnail in parser.links:
        if not href:
            continue
        candidate = href
        if candidate.startswith("/") and domain == "youtube.com":
            candidate = "https://www.youtube.com" + candidate
        candidate = _unwrap_search_url(candidate)
        parsed = urlparse(candidate)
        host = (parsed.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        if parsed.scheme not in ("http", "https"):
            continue
        if not (host == domain or host.endswith("." + domain)):
            continue
        if not _is_video_page_url(label, domain, candidate):
            continue
        candidate = candidate.split("#", 1)[0]
        if candidate in seen:
            continue
        seen.add(candidate)
        digest = hashlib.sha256(candidate.encode("utf-8")).hexdigest()[:20]
        rows.append({
            "id": digest,
            "webpage_url": candidate,
            "title": title or (label + " video"),
            "extractor_key": label,
            "thumbnail": thumbnail,
            "_indexed_result": True,
            "duration": 0,
        })
        if len(rows) >= limit:
            break
    return rows


def _parse_bing_rss_results(xml_text, label, domain, limit):
    rows, seen = [], set()
    try:
        root = ElementTree.fromstring(xml_text or "")
    except (ElementTree.ParseError, ValueError):
        return rows
    for item in root.findall(".//item"):
        link = item.findtext("link") or ""
        title = item.findtext("title") or (label + " video")
        image_node = item.find("{http://search.yahoo.com/mrss/}thumbnail")
        thumbnail = (image_node.get("url") if image_node is not None else "") or ""
        if not thumbnail:
            enclosure = item.find("enclosure")
            thumbnail = (enclosure.get("url") if enclosure is not None else "") or ""
        candidate = _unwrap_search_url(link)
        if not _is_video_page_url(label, domain, candidate):
            continue
        candidate = candidate.split("#", 1)[0]
        if candidate in seen:
            continue
        seen.add(candidate)
        rows.append({
            "id": hashlib.sha256(candidate.encode("utf-8")).hexdigest()[:20],
            "webpage_url": candidate,
            "title": title,
            "extractor_key": label,
            "thumbnail": thumbnail,
            "_indexed_result": True,
            "duration": 0,
        })
        if len(rows) >= limit:
            break
    return rows


class _OpenGraphImageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.image = ""

    def handle_starttag(self, tag, attrs):
        if tag != "meta" or self.image:
            return
        values = {str(k).lower(): str(v or "") for k, v in attrs}
        key = (values.get("property") or values.get("name") or "").lower()
        candidate = values.get("content", "").strip()
        if key in ("og:image", "og:image:secure_url", "twitter:image", "twitter:image:src") and candidate.startswith(("https://", "http://")):
            self.image = candidate


def _fetch_open_graph_thumbnail(page_url):
    """Best-effort poster lookup for indexed results whose search snippet has no image."""
    try:
        request = Request(page_url, headers={
            "User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.8",
        })
        with urlopen(request, timeout=1.6) as response:
            body = response.read(512 * 1024).decode("utf-8", "replace")
        parser = _OpenGraphImageParser()
        parser.feed(body)
        return parser.image
    except Exception:
        return ""


def _enrich_missing_thumbnails(items, maximum=12):
    """Resolve missing public poster metadata concurrently without holding up the whole feed."""
    targets = [item for item in items if item.get("_indexed_result") and not item.get("thumbnail")][:maximum]
    if not targets:
        return items
    pool = ThreadPoolExecutor(max_workers=min(8, len(targets)))
    futures = {pool.submit(_fetch_open_graph_thumbnail, item["url"]): item for item in targets}
    try:
        done, _pending = wait(set(futures), timeout=1.45)
        for future in done:
            item = futures[future]
            try:
                thumbnail = future.result()
                if thumbnail:
                    item["thumbnail"] = thumbnail
            except Exception:
                pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return items

def _fetch_youtube_html_page(query, per_source):
    """Fallback discovery when yt-dlp's search endpoint is blocked or empty."""
    endpoint = "https://www.youtube.com/results?" + urlencode({"search_query": query})
    request = Request(endpoint, headers={
        "User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/128.0.0.0 Mobile Safari/537.36",
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.8",
    })
    with urlopen(request, timeout=4.0) as response:
        html = response.read(3 * 1024 * 1024).decode("utf-8", "replace")
    rows = _parse_public_search_results(html, "YouTube", "youtube.com", per_source)
    if rows:
        return rows
    ids = list(dict.fromkeys(re.findall(r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"', html)))
    return [{
        "id": video_id,
        "webpage_url": "https://www.youtube.com/watch?v=" + video_id,
        "title": "YouTube video · " + query,
        "extractor_key": "Youtube",
        "duration": 0,
    } for video_id in ids[:per_source]]


def _fetch_youtube_discovery(query, per_source, offset=0):
    """Try public YouTube HTML and indexed results without serial timeout stacking."""
    pool = ThreadPoolExecutor(max_workers=2)
    futures = {
        pool.submit(_fetch_youtube_html_page, query, per_source),
        pool.submit(_fetch_indexed_platform_page, "YouTube", "youtube.com", query, per_source, offset),
    }
    results = []
    deadline = time.monotonic() + 3.8
    first_result_at = None
    try:
        while futures and time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            if first_result_at is not None:
                remaining = min(remaining, max(0.0, first_result_at + 0.35 - time.monotonic()))
            if remaining <= 0:
                break
            done, futures = wait(futures, timeout=remaining, return_when=FIRST_COMPLETED)
            for future in done:
                try:
                    rows = future.result()
                    if rows:
                        results.extend(rows)
                        if first_result_at is None:
                            first_result_at = time.monotonic()
                except Exception:
                    pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    unique, seen = [], set()
    for row in results:
        url = row.get("webpage_url") or row.get("url") or row.get("id")
        if url and url not in seen:
            seen.add(url)
            unique.append(row)
    return unique[:per_source]


def _fetch_indexed_platform_page(label, domain, query, per_source, offset=0):
    """Query public indexes concurrently, returning concrete video routes only."""
    search_query = "site:%s %s" % (domain, query)
    # Search engines expose different page-offset parameters. Without these,
    # every indexed platform returned its first page forever, even while the
    # app advanced its feed page counter.
    offset = max(0, int(offset or 0))
    endpoints = (
        ("rss", "https://www.bing.com/search?" + urlencode({"format": "rss", "q": search_query, "first": offset + 1})),
        ("html", "https://html.duckduckgo.com/html/?" + urlencode({"q": search_query, "s": offset})),
        ("html", "https://www.google.com/search?" + urlencode({"tbm": "vid", "q": search_query, "start": offset})),
    )

    def fetch(kind, endpoint):
        request = Request(endpoint, headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "application/rss+xml,application/xml,text/html;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.8",
        })
        with urlopen(request, timeout=3.2) as response:
            body = response.read(2 * 1024 * 1024).decode("utf-8", "replace")
        return (_parse_bing_rss_results(body, label, domain, per_source)
                if kind == "rss"
                else _parse_public_search_results(body, label, domain, per_source))

    pool = ThreadPoolExecutor(max_workers=3)
    futures = {pool.submit(fetch, kind, endpoint) for kind, endpoint in endpoints}
    failures, results = [], []
    deadline = time.monotonic() + 4.2
    first_result_at = None
    try:
        while futures and time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            if first_result_at is not None:
                # Let independent indexes contribute before finalizing this
                # platform's batch. A 300 ms cutoff was too eager: the first
                # engine often won and slower but useful index results vanished.
                remaining = min(remaining, max(0.0, first_result_at + 0.9 - time.monotonic()))
            if remaining <= 0:
                break
            done, futures = wait(futures, timeout=remaining, return_when=FIRST_COMPLETED)
            for future in done:
                try:
                    rows = future.result()
                    if rows:
                        results.extend(rows)
                        if first_result_at is None:
                            first_result_at = time.monotonic()
                except Exception as exc:
                    failures.append(str(exc)[:90])
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    unique, seen = [], set()
    for row in results:
        url = row.get("webpage_url") or row.get("url") or row.get("id")
        if url and url not in seen:
            seen.add(url)
            unique.append(row)
            if len(unique) >= per_source:
                break
    if unique:
        return unique
    if failures:
        raise RuntimeError("public indexes unavailable: " + "; ".join(failures[:2]))
    return []


def _discovery_entry_url(entry, prefix):
    """Return a real destination URL; only native YouTube search may synthesize one."""
    url = (entry.get("webpage_url") or entry.get("original_url") or entry.get("url") or "")
    video_id = str(entry.get("id") or "")
    if not url.startswith(("https://", "http://")) and video_id and prefix == "ytsearch":
        return "https://www.youtube.com/watch?v=" + video_id
    return url if url.startswith(("https://", "http://")) else ""


def _fetch_platform_page(prefix, label, domain, query, surface, offset, per_source):
    if prefix == "websearch" and domain:
        search_query = (query + " short video").strip() if surface == "shorts" else query
        return _fetch_indexed_platform_page(label, domain, search_query, per_source, offset)

    search_query = query if not domain else "%s site:%s" % (query, domain)
    if surface == "shorts":
        search_query = (search_query + (" #shorts" if prefix == "ytsearch" else " short video")).strip()
    search_term = "%s%d:%s" % (prefix, offset + per_source, search_query)

    def native_search():
        options = {
            "quiet": True, "no_warnings": True, "skip_download": True,
            "extract_flat": "in_playlist", "noplaylist": False,
            "playliststart": offset + 1,
            "playlistend": offset + per_source,
            "socket_timeout": 4.0,
            "retries": 0,
            "extractor_retries": 0,
        }
        with yt_dlp.YoutubeDL(options) as ydl:
            result = ydl.extract_info(search_term, download=False)
        return (result or {}).get("entries") or []

    if label == "YouTube" and domain is None:
        # Race native yt-dlp search against the public HTML/index fallbacks.
        # The old serial chain could take 14+ seconds, longer than either
        # Home's or Shorts' overall discovery deadline, yielding false empty feeds.
        pool = ThreadPoolExecutor(max_workers=2)
        futures = {pool.submit(native_search), pool.submit(_fetch_youtube_discovery, query, per_source, offset)}
        results = []
        deadline = time.monotonic() + 4.8
        first_result_at = None
        try:
            while futures and time.monotonic() < deadline:
                remaining = deadline - time.monotonic()
                if first_result_at is not None:
                    remaining = min(remaining, max(0.0, first_result_at + 0.35 - time.monotonic()))
                if remaining <= 0:
                    break
                done, futures = wait(futures, timeout=remaining, return_when=FIRST_COMPLETED)
                for future in done:
                    try:
                        rows = future.result()
                        if rows:
                            results.extend(rows)
                            if first_result_at is None:
                                first_result_at = time.monotonic()
                    except Exception:
                        pass
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        unique, seen = [], set()
        for row in results:
            url = row.get("webpage_url") or row.get("original_url") or row.get("url") or row.get("id")
            if url and url not in seen:
                seen.add(url)
                unique.append(row)
        return unique[:per_source]

    return native_search()



def _fetch_youtube_playlists(query, limit=8, offset=0):
    """Discover public YouTube playlist pages separately from video search."""
    query = (query or "").strip() or "popular videos"
    limit = max(1, min(int(limit or 8), 16))
    offset = max(0, int(offset or 0))
    options = {
        "quiet": True, "no_warnings": True, "skip_download": True,
        "extract_flat": "in_playlist", "noplaylist": False,
        "playliststart": offset + 1, "playlistend": offset + limit,
        "socket_timeout": 5.0, "retries": 0, "extractor_retries": 0,
    }
    rows = []
    try:
        # YouTube's search extractor defaults to videos only. Use the
        # native playlist filter (sp=EgIQAw==) instead of ytsearch, which
        # cannot discover playlist entities.
        search_url = "https://www.youtube.com/results?" + urlencode({
            "search_query": query,
            "sp": "EgIQAw==",
        })
        with yt_dlp.YoutubeDL(options) as ydl:
            result = ydl.extract_info(search_url, download=False)
        for entry in (result or {}).get("entries") or []:
            if not isinstance(entry, dict):
                continue
            candidate = (entry.get("webpage_url") or entry.get("url") or "")
            playlist_id = str(entry.get("id") or "")
            if not candidate.startswith(("https://", "http://")) and playlist_id:
                candidate = "https://www.youtube.com/playlist?list=" + playlist_id
            parsed = urlparse(candidate)
            query_values = parse_qs(parsed.query)
            if not (parsed.hostname or "").lower().endswith("youtube.com"):
                continue
            if not (parsed.path.rstrip("/") == "/playlist" and query_values.get("list")):
                continue
            playlist_id = query_values["list"][0]
            count = entry.get("playlist_count") or entry.get("n_entries") or 0
            try:
                count = max(0, int(count))
            except (TypeError, ValueError):
                count = 0
            thumbnail = entry.get("thumbnail") or ""
            thumbnails = entry.get("thumbnails") or []
            if not thumbnail and thumbnails:
                thumbnail = thumbnails[-1].get("url") or thumbnails[0].get("url") or ""
            rows.append({
                "id": playlist_id, "url": candidate, "title": entry.get("title") or "YouTube playlist",
                "thumbnail": thumbnail, "uploader": entry.get("uploader") or entry.get("channel") or "",
                "playlist_count": count, "platform": "YouTube",
            })
            if len(rows) >= limit:
                break
    except Exception:
        return []
    unique, seen = [], set()
    for row in rows:
        if row["url"] not in seen:
            seen.add(row["url"])
            unique.append(row)
    return unique


def _candidate_was_seen(url, request_seen, persistent_seen):
    """Apply the same cross-session deduplication rule on every feed page."""
    return bool(url) and (url in request_seen or url in persistent_seen)


def _discovery_has_more(source_has_more, generic_discovery):
    """Keep bounded generic discovery moving past empty/deduplicated pages."""
    return bool(source_has_more or generic_discovery)


def search_videos(query, limit=24, page=0, profile_json='{}', surface='home'):
    """Build one mixed feed from YouTube plus Google-indexed public video pages on other platforms."""
    query = (query or "").strip() or "popular videos"
    limit = max(1, min(int(limit or 24), 32))
    page = max(0, int(page or 0))
    if surface == "music":
        search_sources = MUSIC_PLATFORM_SEARCHES
    elif surface in ("videos", "home"):
        search_sources = VIDEO_PLATFORM_SEARCHES
    else:
        search_sources = PLATFORM_SEARCHES
    videos, errors, source_has_more = [], [], False
    seen = set()
    try:
        profile = json.loads(profile_json or "{}")
    except (TypeError, ValueError):
        profile = {}
    if not isinstance(profile, dict):
        profile = {}
    # Search intent is a first-class context feature for the same ranker used
    # by Home and Shorts, not a fabricated engagement metric.
    profile["active_query"] = query
    seen_urls = set(profile.get("seen_urls", []) or [])
    generic_home = query.lower() in {"popular videos", "trending videos", "for you"}
    generic_shorts = surface == "shorts" and query.lower() in {
        "popular short videos reels shorts", "popular shorts", "trending shorts"
    }
    home_lanes = (
        "music performances", "gaming highlights", "sports highlights",
        "comedy clips", "technology videos", "movie trailers",
        "dance videos", "viral creator videos", "documentary clips",
        "food and travel videos", "live events", "animation videos",
        "viral short videos and reels", "funny creator shorts",
        "sports shorts highlights", "music shorts and dance reels",
    )
    shorts_lanes = (
        "viral dance shorts", "funny comedy shorts", "gaming shorts",
        "sports moments shorts", "music shorts", "creator reels",
        "food shorts", "satisfying videos shorts", "pet videos shorts",
        "movie scene shorts", "travel shorts", "tech shorts",
    )
    # Home discovery fans out across independent video platforms. YouTube uses
    # yt-dlp's native search; other providers use domain-targeted public-index
    # searches. Unavailable providers are allowed to fail independently.
    if generic_home:
        search_sources = VIDEO_PLATFORM_SEARCHES
    elif generic_shorts:
        # Shorts discovery must not depend on YouTube alone. Query independent
        # public video indexes in parallel so one blocked provider cannot empty
        # the entire vertical feed.
        search_sources = [
            # Search the explicit YouTube Shorts route so regular /watch videos
            # cannot leak into the Shorts surface.
            ("websearch", "YouTube", "youtube.com/shorts"),
            ("websearch", "Instagram", "instagram.com"),
            ("websearch", "TikTok", "tiktok.com"),
            ("websearch", "Facebook", "facebook.com"),
            ("websearch", "Vimeo", "vimeo.com"),
            ("websearch", "Dailymotion", "dailymotion.com"),
            ("websearch", "Reddit", "reddit.com"),
            ("websearch", "X", "x.com"),
            ("websearch", "Rumble", "rumble.com"),
            ("websearch", "Twitch", "twitch.tv"),
        ]
    per_source = max(
        12 if surface == "music" else 8,
        (limit + max(1, len(search_sources)) - 1) // max(1, len(search_sources))
    )
    offset = page * per_source
    rotation_epoch = int(time.time() // 1800)

    # Return a useful first batch on a bounded deadline. The previous
    # executor context manager waited for every provider (up to 9 seconds),
    # so one slow Google-indexed source held the entire Home feed hostage.
    pool = ThreadPoolExecutor(max_workers=min(10, len(search_sources)))
    futures = {}
    playlist_future = None
    playlists = []
    cooling_providers = []
    for source_index, (prefix, label, domain) in enumerate(search_sources):
        if _provider_is_cooling_down(label, domain):
            cooling_providers.append(label)
            continue
        effective_query = query
        effective_offset = offset
        if generic_home:
            # Four pages rotate through the full mix of regular-video and
            # short-form topic lanes before advancing each lane's offset.
            lane_index = (rotation_epoch + (page % 4) * 4 + source_index * 3) % len(home_lanes)
            effective_query = home_lanes[lane_index]
            effective_offset = (page // 4) * per_source
        elif generic_shorts:
            # Rotate each platform through distinct short-form topics. Web
            # providers use public-index results; YouTube uses its own Shorts
            # search plus the HTML/index fallback when yt-dlp returns empty.
            lane_index = (rotation_epoch + (page % len(shorts_lanes))
                          + source_index * 5) % len(shorts_lanes)
            effective_query = shorts_lanes[lane_index]
            effective_offset = (page // len(shorts_lanes)) * per_source
        futures[pool.submit(
            _fetch_platform_page, prefix, label, domain, effective_query,
            surface, effective_offset, per_source
        )] = (label, domain, prefix)
    if surface in ("home", "search", "videos") and page == 0:
        playlist_future = pool.submit(_fetch_youtube_playlists, query, min(8, limit), 0)
    pending = set(futures)
    if playlist_future is not None:
        pending.add(playlist_future)
    # Cold-start discovery is deliberately bounded; cached results render
    # immediately while this request replenishes the next batch.
    deadline = time.monotonic() + (7.5 if surface in ("home", "search") else (7.0 if surface == "shorts" else 4.5))
    first_result_at = None
    try:
        # Once the first source responds, allow a short aggregation window for
        # other providers. Breaking on the first non-empty result made the feed
        # effectively single-platform even though all providers were queried.
        while pending and time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            if first_result_at is not None:
                # Give slower independent platform indexes time to contribute;
                # the previous 3-second cutoff often finalized a YouTube-heavy
                # batch before the other public indexes returned.
                remaining = min(remaining, max(0.0, first_result_at + 4.8 - time.monotonic()))
            if remaining <= 0:
                break
            done, pending = wait(
                pending,
                timeout=min(remaining, 0.6 if first_result_at is not None else remaining),
                return_when=FIRST_COMPLETED,
            )
            if not done:
                continue
            for future in done:
                if future is playlist_future:
                    try:
                        playlists.extend(future.result() or [])
                    except Exception as exc:
                        errors.append("YouTube playlists: %s" % str(exc)[:120])
                    continue
                label, domain, prefix = futures[future]
                try:
                    entries = future.result()
                    _record_provider_result(label, domain, True)
                    if len(entries) >= per_source:
                        source_has_more = True
                    for entry in entries:
                        if not entry:
                            continue
                        video_id = str(entry.get("id") or "")
                        url = _discovery_entry_url(entry, prefix)
                        if not url:
                            continue
                        host_platform = _platform_name(url, entry.get("extractor_key") or entry.get("extractor"), label)
                        if domain and host_platform != label:
                            continue
                        if _candidate_was_seen(url, seen, seen_urls):
                            continue
                        seen.add(url)
                        extractor = entry.get("extractor_key") or entry.get("extractor") or label
                        videos.append({
                            "id": video_id or url,
                            "title": entry.get("title") or "Untitled video",
                            "url": url,
                            "thumbnail": _entry_thumbnail(entry, video_id, extractor),
                            "_indexed_result": bool(entry.get("_indexed_result")),
                            "uploader": entry.get("uploader") or entry.get("channel") or "",
                            "duration": int(entry.get("duration") or 0),
                            "upload_date": entry.get("upload_date") or "",
                            "view_count": int(entry.get("view_count") or 0),
                            "like_count": int(entry.get("like_count") or 0),
                            "subscriber_count": int(entry.get("channel_follower_count") or entry.get("subscriber_count") or 0),
                            "channel_handle": entry.get("channel_handle") or entry.get("uploader_handle") or "",
                            "avatar": entry.get("channel_thumbnail") or entry.get("uploader_thumbnail") or entry.get("channel_avatar") or "",
                            "creator_url": entry.get("channel_url") or entry.get("uploader_url") or "",
                            "channel_id": entry.get("channel_id") or entry.get("channel") or "",
                            "platform": host_platform,
                        })
                except Exception as exc:
                    _record_provider_result(label, domain, False)
                    errors.append("%s: %s" % (label, str(exc)[:140]))
            if videos and first_result_at is None:
                first_result_at = time.monotonic()
    finally:
        # Do not block this request while slow providers finish in the background.
        pool.shutdown(wait=False, cancel_futures=True)
    if playlist_future is not None and playlist_future in pending:
        # Playlist discovery is best-effort and must never hold up video results.
        pending.discard(playlist_future)
    if pending:
        # A timed-out provider is not evidence that another page exists.
        # Keep the timeout visible, but only a full result page or a rotating
        # generic discovery lane should advertise more results.
        # Preserve which providers missed the feed deadline. Returning only a
        # generic "no public video" message hid the actual failure mode.
        for future in pending:
            label, domain, _prefix = futures[future]
            # A single feed deadline miss is not proof that a provider is
            # unhealthy. Do not trip its circuit breaker: slower public search
            # indexes must get another chance on the next page/refresh.
            errors.append("%s: search timed out before returning results" % label)
    if cooling_providers:
        errors.extend("%s: temporarily cooling down after repeated failures" % label
                      for label in cooling_providers)

    if surface == "shorts":
        videos = [item for item in videos if _is_short_candidate(item)]
        # A generic search phrase can return long-form videos. Retry with
        # explicit Shorts-oriented terms before reporting an empty feed.
        if len(videos) < min(8, limit):
            fallback_queries = ("viral short videos", "trending reels",
                                "popular creator clips")
            # Refill Shorts from every eligible video platform, not just YouTube.
            # Each platform gets a short-form query and competes on the same deadline.
            fallback_sources = [
                source for source in search_sources
                if not _provider_is_cooling_down(source[1], source[2])
            ]
            fallback_pool = ThreadPoolExecutor(max_workers=min(10, max(1, len(fallback_sources))))
            fallback_futures = {
                fallback_pool.submit(
                    _fetch_platform_page, prefix, label, domain,
                    fallback_queries[index % len(fallback_queries)],
                    "shorts", offset, per_source
                ): (label, domain, prefix)
                for index, (prefix, label, domain) in enumerate(fallback_sources)
            }
            fallback_pending = set(fallback_futures)
            fallback_deadline = time.monotonic() + 3.5
            try:
                # Collect the full short deadline rather than stopping after
                # the first platform supplies eight clips. Otherwise one fast
                # provider can monopolize Shorts instead of keeping it mixed.
                while fallback_pending and time.monotonic() < fallback_deadline:
                    remaining = fallback_deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    done, fallback_pending = wait(
                        fallback_pending, timeout=remaining, return_when=FIRST_COMPLETED
                    )
                    if not done:
                        break
                    for future in done:
                        fallback_label, fallback_domain, fallback_prefix = fallback_futures[future]
                        try:
                            fallback_entries = future.result()
                            _record_provider_result(fallback_label, fallback_domain, True)
                            if len(fallback_entries) >= per_source:
                                source_has_more = True
                            for entry in fallback_entries:
                                if not entry:
                                    continue
                                video_id = str(entry.get("id") or "")
                                url = _discovery_entry_url(entry, fallback_prefix)
                                if not url:
                                    continue
                                detected_platform = _platform_name(
                                    url, entry.get("extractor_key") or entry.get("extractor"), fallback_label
                                )
                                if fallback_domain and detected_platform != fallback_label:
                                    continue
                                item = {
                                    "id": video_id or url,
                                    "title": entry.get("title") or "Short video",
                                    "url": url,
                                    "thumbnail": _entry_thumbnail(entry, video_id,
                                        entry.get("extractor_key") or entry.get("extractor")),
                                    "_indexed_result": bool(entry.get("_indexed_result")),
                                    "uploader": entry.get("uploader") or entry.get("channel") or "",
                                    "duration": int(entry.get("duration") or 0),
                                    "upload_date": entry.get("upload_date") or "",
                                    "view_count": int(entry.get("view_count") or 0),
                                    "like_count": int(entry.get("like_count") or 0),
                                    "subscriber_count": int(entry.get("channel_follower_count") or entry.get("subscriber_count") or 0),
                                    "channel_handle": entry.get("channel_handle") or entry.get("uploader_handle") or "",
                                    "avatar": entry.get("channel_thumbnail") or entry.get("uploader_thumbnail") or entry.get("channel_avatar") or "",
                                    "creator_url": entry.get("channel_url") or entry.get("uploader_url") or "",
                                    "channel_id": entry.get("channel_id") or entry.get("channel") or "",
                                    "platform": detected_platform,
                                }
                                if _is_short_candidate(item) and not _candidate_was_seen(url, seen, seen_urls):
                                    videos.append(item)
                                    seen.add(url)
                        except Exception as exc:
                            _record_provider_result(fallback_label, fallback_domain, False)
                            errors.append("%s Shorts fallback: %s" % (fallback_label, str(exc)[:100]))
            finally:
                # Slow fallback searches must not hold up an already usable feed.
                fallback_pool.shutdown(wait=False, cancel_futures=True)

    # The Videos tab is regular-video-only. Exclude explicit Shorts/Reels
    # routes while retaining short-duration ordinary videos.
    if surface == "videos":
        videos = [item for item in videos if not _is_explicit_short_route(item)]

    # Rank within each platform, then round-robin the ranked queues. Ranking
    # the combined list after mixing used to undo the platform balance: a single
    # high-scoring provider could occupy nearly every visible feed slot.
    grouped = {}
    for item in videos:
        grouped.setdefault(item["platform"], []).append(item)
    source_counts = {platform: len(items) for platform, items in grouped.items()}
    ranked_groups = {
        platform: recommendation_engine.rank_candidates(items, profile, surface)
        for platform, items in grouped.items()
    }
    mixed = []
    # Provider futures complete in nondeterministic order. Keep the feed's
    # configured source order stable so the first visible platform does not
    # flip between refreshes merely because one network request won a race.
    configured_platform_order = [label for _prefix, label, _domain in search_sources]
    platform_priority = {label: index for index, label in enumerate(configured_platform_order)}
    platform_order = sorted(
        ranked_groups,
        key=lambda platform: (platform_priority.get(platform, len(platform_priority)), platform),
    )
    while any(ranked_groups.values()):
        for platform in platform_order:
            if ranked_groups[platform]:
                mixed.append(ranked_groups[platform].pop(0))
    # Resolve public poster metadata concurrently when search indexes omit images.
    mixed = _enrich_missing_thumbnails(mixed, maximum=min(16, limit))

    if not mixed and not playlists:
        detail = " | ".join(errors[:3]) if errors else "No source returned a playable public video."
        return json.dumps({"ok": False, "query": query,
                           "error": "Video sources are temporarily unavailable. " + detail,
                           "videos": [], "has_more": _discovery_has_more(
                               source_has_more, generic_home or generic_shorts
                           )})
    return json.dumps({
        "ok": True, "query": query, "videos": mixed[:limit],
        "playlists": playlists[:8],
        "sources": sorted(source_counts),
        "source_counts": source_counts,
        # Keep provider failures visible when some platforms returned results.
        # This lets the app explain a YouTube-only response instead of silently
        # presenting it as a complete cross-platform result set.
        "provider_errors": errors[:6],
        "has_more": _discovery_has_more(
            source_has_more, generic_home or generic_shorts
        ),
    })



def _subtitle_tracks(info):
    """Expose both manual and automatic caption URLs supported by Media3."""
    tracks = []
    seen_urls = set()
    sources = (
        info.get("subtitles") or {},
        info.get("automatic_captions") or {},
    )
    for source in sources:
        for language, entries in source.items():
            for entry in entries or []:
                url = str(entry.get("url") or "")
                ext = str(entry.get("ext") or "").lower()
                if not url:
                    continue
                # YouTube commonly exposes automatic captions as json3/srv*
                # timed-text tracks. Ask that same public caption URL for VTT,
                # which Media3 can render natively instead of hiding the track.
                if ext in ("json3", "srv1", "srv2", "srv3") and (
                    "youtube.com/api/timedtext" in url or "youtube.com" in url
                ):
                    if re.search(r"([?&])fmt=", url):
                        url = re.sub(r"([?&])fmt=[^&]*", r"\1fmt=vtt", url, count=1)
                    else:
                        url += ("&" if "?" in url else "?") + "fmt=vtt"
                    ext = "vtt"
                if ext not in ("vtt", "ttml", "srt", "ass", "ssa"):
                    continue
                if url in seen_urls:
                    continue
                seen_urls.add(url)
                tracks.append({
                    "url": url,
                    "language": str(language),
                    "ext": ext,
                    "name": str(entry.get("name") or language),
                })
                if len(tracks) >= 12:
                    return tracks
    return tracks

def _safe_context_headers(headers_json):
    """Parse browser request context locally; cookies are never logged or cloud-synced."""
    allowed = {
        "user-agent": "User-Agent",
        "referer": "Referer",
        "origin": "Origin",
        "accept": "Accept",
        "accept-language": "Accept-Language",
        "cookie": "Cookie",
    }
    try:
        raw = json.loads(headers_json) if isinstance(headers_json, str) else headers_json
    except (TypeError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    safe = {}
    for key, value in raw.items():
        name = allowed.get(str(key).strip().lower())
        text = str(value).strip()
        if name and text and len(text) <= 4096 and "\r" not in text and "\n" not in text:
            safe[name] = text
    return safe


def _media_headers(media_format, info, context_headers=None):
    """Forward only ordinary playback headers needed by the native HTTP data source."""
    allowed = {"user-agent", "referer", "origin", "accept", "accept-language", "cookie"}
    merged = {}
    sources = (
        info.get("http_headers") or {},
        (media_format or {}).get("http_headers") or {},
        context_headers or {},
    )
    for source in sources:
        for key, value in source.items():
            name = str(key).strip()
            text = str(value).strip()
            if name.lower() in allowed and text and len(text) <= 4096 and "\r" not in text and "\n" not in text:
                merged[name] = text
    return merged


def _resolve_playback_url_uncached(page_url, qjs_path=None, headers_json=None):
    """Resolve combined media or a compatible separate video/audio pair for Media3 playback."""
    try:
        request_headers = _safe_context_headers(headers_json)
        # Vimeo and several other providers reject extraction requests that
        # arrive without the originating page context. Preserve any browser
        # supplied values, but provide a conservative source-page fallback.
        parsed_page = urlparse(page_url)
        if parsed_page.scheme in ("http", "https"):
            request_headers.setdefault("Referer", page_url)
            request_headers.setdefault("User-Agent",
                "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")
        options = {
            "quiet": True, "no_warnings": True, "skip_download": True,
            "noplaylist": True,
            "cachedir": False,
            # A short-form feed should start quickly on mobile networks; cap
            # normal selection at 720p and prefer broadly hardware-decodable AVC.
            # Progressive formats avoid a second audio request and start sooner;
            # adaptive audio/video pairs are used only when no combined file exists.
            "format": "best[height<=720][vcodec^=avc1][acodec!=none]/best[height<=720][vcodec!=none][acodec!=none]/bestvideo[height<=720]+bestaudio/best[vcodec!=none][acodec!=none]/best",
            "socket_timeout": 5,
            "retries": 0,
            "extractor_retries": 0,
            "fragment_retries": 0,
        }
        # YouTube's player clients do not expose identical metadata or formats.
        # Ask several public clients in one extraction pass, as yt-dlp supports,
        # instead of depending on one web client that may omit audio/captions.
        if _platform_name(page_url) == "YouTube":
            options["extractor_args"] = {
                "youtube": {"player_client": ["android", "web_safari", "tv"]}
            }
        if qjs_path and os.path.isfile(qjs_path):
            options["js_runtimes"] = {"quickjs": {"path": qjs_path}}
        if request_headers:
            options["http_headers"] = request_headers
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(page_url, download=False)
        if info.get("_type") == "playlist" or info.get("entries") is not None:
            return json.dumps({"ok": False, "url": "", "video_url": "", "audio_url": "",
                               "error": "This link points to a channel or playlist, not a single video."})
        formats = info.get("formats") or []
        manifests = [
            f for f in formats
            if f.get("url") and f.get("url") != page_url
            and (
                str(f.get("protocol", "")).lower() in ("m3u8", "m3u8_native", "dash")
                or str(f.get("url", "")).lower().split("?", 1)[0].endswith((".m3u8", ".mpd"))
            )
        ]
        try:
            duration = float(info.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0
        # Prefer adaptive manifests for long-form and live playback, while
        # keeping short clips on direct progressive URLs for faster first frame.
        # Live streams and longer videos benefit from adaptive manifests;
        # short clips keep a combined progressive file for faster startup.
        prefer_adaptive = bool(info.get("is_live")) or duration >= 60
        requested = info.get("requested_formats") or []
        if len(requested) >= 2:
            video = next((f for f in requested if f.get("vcodec") not in (None, "none")), None)
            audio = next((f for f in requested if f.get("acodec") not in (None, "none")), None)
            if (video and audio and video.get("url") and audio.get("url")
                    and video.get("url") != page_url and audio.get("url") != page_url):
                return json.dumps({
                    "ok": True, "url": "", "video_url": video["url"], "audio_url": audio["url"],
                    "title": info.get("title") or "", "description": info.get("description") or "",
                "view_count": int(info.get("view_count") or 0),
                "like_count": int(info.get("like_count") or 0),
                "subscriber_count": int(info.get("channel_follower_count") or info.get("subscriber_count") or 0),
                "channel_handle": str(info.get("channel_handle") or info.get("uploader_id") or ""),
                "channel_id": str(info.get("channel_id") or info.get("channel") or ""),
                "avatar": str(info.get("channel_thumbnail") or info.get("uploader_thumbnail") or ""),
                "creator_url": str(info.get("channel_url") or info.get("uploader_url") or ""),
                    "subtitles": _subtitle_tracks(info),
                    "video_headers": _media_headers(video, info, request_headers),
                    "audio_headers": _media_headers(audio, info, request_headers),
                    "mode": "merged_tracks",
                })

        # Some extractors expose separate audio/video formats but omit yt-dlp's
        # requested_formats metadata. Pair them explicitly instead of returning
        # info.url when that URL is only a silent video track.
        video_only = [
            f for f in formats if f.get("url")
            and f.get("vcodec") not in (None, "none")
            and f.get("acodec") in (None, "none")
        ]
        audio_only = [
            f for f in formats if f.get("url")
            and f.get("acodec") not in (None, "none")
            and f.get("vcodec") in (None, "none")
        ]
        if video_only and audio_only:
            video_only.sort(key=lambda f: (f.get("height") or 0, f.get("tbr") or 0), reverse=True)
            audio_only.sort(key=lambda f: (f.get("abr") or 0, f.get("tbr") or 0), reverse=True)
            video, audio = video_only[0], audio_only[0]
            return json.dumps({
                "ok": True, "url": "", "video_url": video["url"], "audio_url": audio["url"],
                "title": info.get("title") or "", "description": info.get("description") or "",
                "view_count": int(info.get("view_count") or 0),
                "like_count": int(info.get("like_count") or 0),
                "subscriber_count": int(info.get("channel_follower_count") or info.get("subscriber_count") or 0),
                "channel_handle": str(info.get("channel_handle") or info.get("uploader_id") or ""),
                "channel_id": str(info.get("channel_id") or info.get("channel") or ""),
                "avatar": str(info.get("channel_thumbnail") or info.get("uploader_thumbnail") or ""),
                "creator_url": str(info.get("channel_url") or info.get("uploader_url") or ""),
                "subtitles": _subtitle_tracks(info),
                "video_headers": _media_headers(video, info, request_headers),
                "audio_headers": _media_headers(audio, info, request_headers),
                "mode": "merged_tracks",
            })

        # Only select a real HLS/DASH manifest after checking yt-dlp's
        # selected audio/video pair. http_dash_segments are individual video
        # renditions, not manifests; selecting one first silently drops audio.
        if manifests and prefer_adaptive:
            manifests.sort(key=lambda f: (f.get("height") or 0, f.get("tbr") or 0), reverse=True)
            manifest = manifests[0]
            return json.dumps({
                "ok": True, "url": manifest["url"], "video_url": "", "audio_url": "",
                "title": info.get("title") or "", "description": info.get("description") or "",
                "view_count": int(info.get("view_count") or 0),
                "like_count": int(info.get("like_count") or 0),
                "subscriber_count": int(info.get("channel_follower_count") or info.get("subscriber_count") or 0),
                "channel_handle": str(info.get("channel_handle") or info.get("uploader_id") or ""),
                "channel_id": str(info.get("channel_id") or info.get("channel") or ""),
                "avatar": str(info.get("channel_thumbnail") or info.get("uploader_thumbnail") or ""),
                "creator_url": str(info.get("channel_url") or info.get("uploader_url") or ""),
                "subtitles": _subtitle_tracks(info),
                "http_headers": _media_headers(manifest, info, request_headers), "mode": "manifest",
            })

        candidates = [
            f for f in formats if f.get("url")
            and f.get("url") != page_url
            and f.get("vcodec") not in (None, "none")
            and f.get("acodec") not in (None, "none")
        ]
        if candidates:
            candidates.sort(key=lambda f: (f.get("height") or 0, f.get("tbr") or 0), reverse=True)
            direct = candidates[0]["url"]
            return json.dumps({"ok": True, "url": direct, "video_url": "", "audio_url": "",
                               "title": info.get("title") or "", "description": info.get("description") or "",
                "view_count": int(info.get("view_count") or 0),
                "like_count": int(info.get("like_count") or 0),
                "subscriber_count": int(info.get("channel_follower_count") or info.get("subscriber_count") or 0),
                "channel_handle": str(info.get("channel_handle") or info.get("uploader_id") or ""),
                "channel_id": str(info.get("channel_id") or info.get("channel") or ""),
                "avatar": str(info.get("channel_thumbnail") or info.get("uploader_thumbnail") or ""),
                "creator_url": str(info.get("channel_url") or info.get("uploader_url") or ""),
                               "subtitles": _subtitle_tracks(info),
                               "http_headers": _media_headers(candidates[0], info, request_headers), "mode": "combined"})

        if manifests:
            manifests.sort(key=lambda f: (f.get("height") or 0, f.get("tbr") or 0), reverse=True)
            manifest = manifests[0]
            return json.dumps({
                "ok": True, "url": manifest["url"], "video_url": "", "audio_url": "",
                "title": info.get("title") or "", "description": info.get("description") or "",
                "view_count": int(info.get("view_count") or 0),
                "like_count": int(info.get("like_count") or 0),
                "subscriber_count": int(info.get("channel_follower_count") or info.get("subscriber_count") or 0),
                "channel_handle": str(info.get("channel_handle") or info.get("uploader_id") or ""),
                "channel_id": str(info.get("channel_id") or info.get("channel") or ""),
                "avatar": str(info.get("channel_thumbnail") or info.get("uploader_thumbnail") or ""),
                "creator_url": str(info.get("channel_url") or info.get("uploader_url") or ""),
                "subtitles": _subtitle_tracks(info),
                "http_headers": _media_headers(manifest, info, request_headers), "mode": "manifest",
            })
        if (info.get("url") and info.get("url") != page_url
                and info.get("vcodec") not in (None, "none")
                and info.get("acodec") not in (None, "none")):
            return json.dumps({"ok": True, "url": info["url"], "video_url": "", "audio_url": "",
                               "title": info.get("title") or "", "description": info.get("description") or "",
                "view_count": int(info.get("view_count") or 0),
                "like_count": int(info.get("like_count") or 0),
                "subscriber_count": int(info.get("channel_follower_count") or info.get("subscriber_count") or 0),
                "channel_handle": str(info.get("channel_handle") or info.get("uploader_id") or ""),
                "channel_id": str(info.get("channel_id") or info.get("channel") or ""),
                "avatar": str(info.get("channel_thumbnail") or info.get("uploader_thumbnail") or ""),
                "creator_url": str(info.get("channel_url") or info.get("uploader_url") or ""),
                               "subtitles": _subtitle_tracks(info),
                               "http_headers": _media_headers(info, info, request_headers), "mode": "direct"})
        return json.dumps({"ok": False, "url": "", "video_url": "", "audio_url": "",
                           "error": "This source did not expose a compatible stream."})
    except Exception as exc:
        detail = str(exc)
        lowered = detail.lower()
        host = (urlparse(page_url).hostname or "").lower()
        if any(term in lowered for term in (
            "confirm you're not a bot", "confirm you’re not a bot",
            "confirm you are not a bot", "verify you're human",
            "verify you are human", "automated queries", "unusual traffic",
            "complete the captcha", "captcha required", "not a robot"
        )):
            detail = (
                "YouTube is asking for anti-bot verification, not simply a Google sign-in. "
                "Open this video in Mobster's built-in browser; if YouTube permits verification "
                "in that session, complete it there and retry. Mobster cannot import the "
                "official YouTube app's private cookies or bypass the challenge."
            )
        elif any(term in lowered for term in ("po token", "potoken", "proof of origin")):
            detail = (
                "YouTube requires a Proof-of-Origin token for this playback request. "
                "Mobster does not have a valid token provider for this session. "
                "Try the official YouTube app/browser or another public source."
            )
        if "vimeo.com" in host and ("http error 401" in lowered or "unauthorized" in lowered):
            detail = (
                "Vimeo denied access to this video (401 Unauthorized). "
                "It may be private, password-protected, restricted to a team/domain, "
                "or require a signed-in Vimeo session. Open the original Vimeo link "
                "in Mobster Browser and sign in if you have permission, then retry "
                "from the browser's detected-media controls. Unlisted links must "
                "include their full URL and privacy hash. Mobster cannot unlock "
                "videos your Vimeo account cannot access."
            )
        elif "http error 401" in lowered or "unauthorized" in lowered:
            detail = (
                "The source rejected Mobster's request (401 Unauthorized). "
                "Open the original link in Mobster Browser, sign in if you have "
                "permission, and retry using detected-media controls."
            )
        return json.dumps({"ok": False, "url": "", "video_url": "", "audio_url": "",
                           "error": detail[:600]})


# Cache only successful resolved streams briefly. This makes a quick revisit or
# a feed-card recompose reuse the extractor result, while short TTLs avoid stale
# signed CDN URLs. Cookie material is included only inside a one-way cache key.
_PLAYBACK_CACHE = {}
_PLAYBACK_CACHE_LOCK = threading.Lock()


def resolve_playback_url(page_url, qjs_path=None, headers_json=None, force_refresh=False):
    safe_headers = _safe_context_headers(headers_json)
    cache_material = str(page_url or "") + "\n" + json.dumps(
        safe_headers, sort_keys=True, separators=(",", ":")
    )
    cache_key = hashlib.sha256(cache_material.encode("utf-8")).hexdigest()
    now = time.monotonic()
    if not force_refresh:
        with _PLAYBACK_CACHE_LOCK:
            cached = _PLAYBACK_CACHE.get(cache_key)
            if cached and cached[0] > now:
                return cached[1]
            if cached:
                _PLAYBACK_CACHE.pop(cache_key, None)

    result = _resolve_playback_url_uncached(page_url, qjs_path, headers_json)
    try:
        payload = json.loads(result)
    except (TypeError, ValueError):
        payload = {}
    if payload.get("ok"):
        with _PLAYBACK_CACHE_LOCK:
            if len(_PLAYBACK_CACHE) >= 96:
                _PLAYBACK_CACHE.pop(next(iter(_PLAYBACK_CACHE)))
            _PLAYBACK_CACHE[cache_key] = (time.monotonic() + 45.0, result)
    return result
