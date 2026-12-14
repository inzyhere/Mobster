"""Anonymous, metadata-only social discovery. No grants in lane or search caches."""
import re
from concurrent.futures import wait
from urllib.parse import parse_qs, urlsplit

import yt_dlp
from feed_provider_lanes import LaneBroker

DOMAINS = {"instagram.com": "Instagram", "facebook.com": "Facebook", "x.com": "X"}
BATCH_SIZE = 2
# Independent admission limits. A stalled extractor cannot consume another's slots.
_METADATA = {domain: LaneBroker(workers=BATCH_SIZE, capacity=128, ttl=180) for domain in DOMAINS}


def canonical(raw):
    """Return provider, canonical HTTPS page and stable media identity, never an arbitrary URL."""
    if not isinstance(raw, str) or len(raw) > 2048 or re.search(r'[\s\\\x00-\x1f]', raw):
        return None
    try:
        u = urlsplit(raw)
        if u.scheme != "https" or u.username is not None or u.port not in (443, None):
            return None
        host = (u.hostname or "").removeprefix("www.")
    except ValueError:
        return None
    path = u.path.rstrip("/")
    if host == "instagram.com":
        m = re.fullmatch(r"/(?:[a-zA-Z0-9_.]{1,30}/)?(reels?|p|tv)/([a-zA-Z0-9_-]{1,64})", path)
        if m:
            route, code = m.groups()
            route = "reel" if route == "reels" else route
            return host, f"https://www.instagram.com/{route}/{code}/", "instagram:" + code
    if host in ("facebook.com", "m.facebook.com"):
        m = re.fullmatch(r"/(reel|(?:[a-zA-Z0-9.\-_]+/)?videos)/(\d{1,25})", path, re.ASCII)
        if m:
            route, code = m.groups()
        elif path in ("/watch", "/video.php"):
            values = parse_qs(u.query).get("v", [])
            if len(values) != 1 or not re.fullmatch("[0-9]{1,25}", values[0]):
                return None
            route, code = "watch", values[0]
        else:
            return None
        suffix = f"reel/{code}" if route == "reel" else "watch/?v=" + code
        return "facebook.com", "https://www.facebook.com/" + suffix, "facebook:" + code
    if host in ("x.com", "twitter.com", "mobile.twitter.com"):
        m = re.fullmatch(r"/([a-zA-Z0-9_]{1,15}|i/web)/status/([0-9]{1,22})(/video/[1-4])?", path)
        if m:
            user, code, index = m.groups()
            suffix = code + (index or "")
            return "x.com", f"https://x.com/{user}/status/{suffix}", "x:" + suffix
    return None


def options(domain):
    # Use the public syndication extractor directly, never retry a rate limited API via another endpoint.
    return dict(allowed_extractors={"x.com": ["twitter"], "instagram.com": ["instagram"],
                                   "facebook.com": ["facebook", "facebook:reel"]}[domain],
                extractor_args={"twitter": {"api": ["syndication"]}},
                quiet=True, no_warnings=True, skip_download=True, noplaylist=True,
                playlistend=1, cachedir=False, socket_timeout=4, retries=0, extractor_retries=0,
                geo_bypass=False, allow_unplayable_formats=False)


def public_video(info):
    if not isinstance(info, dict) or info.get("has_drm") or info.get("is_private"):
        return False
    if info.get("availability") not in (None, "public") or info.get("is_live"):
        return False
    if info.get("age_limit") and int(info["age_limit"]) >= 18:
        return False
    for fmt in info.get("formats") or [info]:
        if not isinstance(fmt, dict) or fmt.get("has_drm") or fmt.get("vcodec") == "none":
            continue
        stream = fmt.get("url")
        if not isinstance(stream, str) or not stream.startswith("https://"):
            continue
        try:
            parsed = urlsplit(stream)
            if not parsed.hostname or parsed.username is not None:
                continue
        except ValueError:
            continue
        ext = (fmt.get("ext") or parsed.path.rsplit(".", 1)[-1]).lower()
        if ext in {"jpg", "jpeg", "png", "gif", "webp", "avif", "mp3", "m4a", "aac", "wav", "ogg"}:
            continue
        if fmt.get("vcodec") or ext in {"mp4", "m3u8", "mov", "m4v", "webm", "mpd"}:
            return True
    return False


def first_video(info):
    if info and info.get("entries") is not None:
        if info.get("availability") not in (None, "public") or info.get("has_drm") or info.get("is_private"):
            return None
        return next((entry for entry in info["entries"] if public_video(entry)), None)
    return info if public_video(info) else None


def metadata(identity):
    domain, url, key = identity
    with yt_dlp.YoutubeDL(options(domain)) as client:
        info = first_video(client.extract_info(url, download=False))
    if not info:
        return None
    # Deliberately project an allowlist. No cookies, HTTP headers, signed streams, or manifests.
    row = {k: info[k] for k in ("title", "description", "uploader", "channel", "channel_id",
           "uploader_id", "uploader_url", "channel_url", "uploader_thumbnail", "thumbnail",
           "duration", "width", "height", "like_count", "view_count", "upload_date", "tags",
           "language") if info.get(k) is not None}
    best = max((f for f in info.get("formats", []) if f.get("height") and f.get("width")
                and not f.get("has_drm")), key=lambda f: f["height"], default={})
    width, height = row.get("width") or best.get("width"), row.get("height") or best.get("height")
    row.update(id=key, webpage_url=url, source_url=url, extractor_key=DOMAINS[domain],
               platform=DOMAINS[domain], width=width or 0, height=height or 0,
               aspect_ratio=width / height if width and height else None,
               playback="resolve_on_demand", embed_provider=domain)
    row["title"] = str(row.get("description") or row.get("title") or DOMAINS[domain]).strip()[:300]
    row.pop("description", None)
    return row


def enrich(domain, results):
    """Do not admit a search snippet, photo, or text-only tweet as playable video."""
    broker = _METADATA[domain]
    pending = {}
    for item in results:
        identity = canonical(item.get("webpage_url"))
        if not identity or identity[0] != domain or identity[2] in pending:
            continue
        future = broker.submit(identity[2], metadata, identity)
        if future:
            pending[identity[2]] = future
        if len(pending) >= BATCH_SIZE:
            break
    if not pending:
        return []
    done, _ = wait(pending.values(), timeout=5)
    valid = []
    failed = False
    for key, future in pending.items():
        if future not in done or future.cancelled() or future.exception():
            failed = True
            broker.consume(key, future)  # Retry failures on the next request.
        elif future.result():
            # The normalizer adds request-specific fields. Keep cached metadata immutable.
            valid.append(dict(future.result()))
    if not valid and failed:
        raise RuntimeError("public video metadata unavailable")
    return valid
