"""Resolve explicit public-domain moving-image files from publisher metadata.

This path is deliberately independent of YouTube and never downloads audio-only
files, interprets descriptions as rights evidence, or invokes page extraction.
The Commons file record identifies the original and its progressive renditions.
"""
import json
import os
import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit
from urllib.request import Request, urlopen


class PublicDomainVideoUnavailable(ValueError):
    pass


COMMONS = "commons.wikimedia.org"
UPLOAD = "upload.wikimedia.org"
LICENSE = "creativecommons.org"
DOMAIN = {"/publicdomain/zero/1.0": {"cc0", "cc0 1.0", "cc0 1.0 universal", "public domain"},
          "/publicdomain/mark/1.0": {"public domain", "public domain mark", "pdm", "pdm 1.0"}}
EXTS = {".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime"}
IDENTITY_EXTS = {**EXTS, ".ogv": "video/ogg"}


def _parts(value):
    try:
        return urlsplit(str(value or ""))
    except (ValueError, TypeError):
        return None


def _clean_https(parts, host):
    try:
        return bool(parts and parts.scheme == "https" and parts.hostname == host and
                    parts.port in (None, 443) and parts.username is None and parts.password is None and
                    not parts.fragment)
    except ValueError:
        return False


def is_commons_file_page(url):
    """Recognize the source page, not its actual CDN file, even if malformed."""
    p = _parts(url)
    return bool(p and p.hostname == COMMONS and unquote(p.path).startswith("/wiki/File:"))


def _canonical_title(url):
    p = _parts(url)
    if not _clean_https(p, COMMONS) or p.query:
        raise PublicDomainVideoUnavailable("Use the canonical HTTPS Wikimedia Commons file page.")
    title = unquote(p.path).removeprefix("/wiki/").replace("_", " ")
    if not title.startswith("File:") or len(title) > 250 or any(c in title for c in "/\\") or any(ord(c) < 32 for c in title):
        raise PublicDomainVideoUnavailable("Invalid Wikimedia Commons file identity.")
    if os.path.splitext(title.lower())[1] not in IDENTITY_EXTS:
        raise PublicDomainVideoUnavailable("This route supports progressive video files only.")
    return title


def _metadata_value(metadata, key):
    obj = metadata.get(key)
    return str(obj.get("value", "") if isinstance(obj, dict) else obj or "").strip()


def _verified_license(metadata):
    name = _metadata_value(metadata, "LicenseShortName").lower()
    url = _metadata_value(metadata, "LicenseUrl")
    copyrighted = _metadata_value(metadata, "Copyrighted").lower()
    restrictions = _metadata_value(metadata, "Restrictions")
    if copyrighted in ("true", "yes", "1") or restrictions:
        return None
    # Commons' structured public-domain template often has no external license
    # URL. Require independent structured flags, never a caption or description.
    if not url:
        if (name == "public domain" and _metadata_value(metadata, "License").lower() == "pd" and
                _metadata_value(metadata, "UsageTerms").lower() == "public domain" and copyrighted == "false"):
            return name, ""
        return None
    parts = _parts(url)
    if not _clean_https(parts, LICENSE) or parts.query:
        return None
    labels = DOMAIN.get(parts.path.rstrip("/"))
    if not labels or name not in labels:
        return None
    return name, "https://creativecommons.org" + parts.path.rstrip("/") + "/"


def _video_file(value, expected_filename):
    p = _parts(value)
    if not _clean_https(p, UPLOAD):
        return None
    if p.query:
        # The official imageinfo response appends exactly these analytics tags.
        # Remove them; never accept credentials or arbitrary delivery queries.
        tags = parse_qs(p.query, keep_blank_values=True)
        if tags != {"utm_source": ["commons.wikimedia.org"],
                    "utm_campaign": ["imageinfo"], "utm_content": ["original"]}:
            return None
    segments = [unquote(s).replace("_", " ") for s in p.path.split("/") if s]
    if segments[:2] != ["wikipedia", "commons"] or any(s in (".", "..") or "/" in s or "\\" in s for s in segments):
        return None
    if expected_filename not in segments:
        return None
    extension = os.path.splitext(segments[-1].lower())[1]
    return (p._replace(query="").geturl(), IDENTITY_EXTS[extension]) if extension in IDENTITY_EXTS else None


def _integer(value):
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def select_public_domain_video(payload, title, prefer_avc=False, height_limit=0):
    pages = (payload.get("query") or {}).get("pages") if isinstance(payload, dict) else None
    if not isinstance(pages, list) or len(pages) != 1:
        raise PublicDomainVideoUnavailable("Publisher could not verify this exact file.")
    page = pages[0]
    if (not isinstance(page, dict) or page.get("missing") is not None or
            page.get("invalid") is not None or page.get("ns") != 6 or
            str(page.get("title", "")).replace("_", " ") != title):
        raise PublicDomainVideoUnavailable("Publisher did not return the requested file.")
    videos = page.get("videoinfo")
    if not isinstance(videos, list) or len(videos) != 1 or not isinstance(videos[0], dict):
        raise PublicDomainVideoUnavailable("Publisher returned no exact video record.")
    info = videos[0]
    if info.get("mediatype") != "VIDEO" or not str(info.get("mime", "")).lower().startswith("video/"):
        raise PublicDomainVideoUnavailable("Only actual video files, not audio or images, are supported.")
    metadata = info.get("extmetadata") or {}
    rights = _verified_license(metadata) if isinstance(metadata, dict) else None
    if not rights:
        raise PublicDomainVideoUnavailable("No explicit public-domain or CC0 license for this entire file.")
    expected = title.removeprefix("File:")
    original = _video_file(info.get("url"), expected)
    if not original:
        raise PublicDomainVideoUnavailable("No matching original file on the publisher CDN.")
    candidates = []
    derivatives = info.get("derivatives") or []
    if isinstance(derivatives, list):
        for row in derivatives:
            if not isinstance(row, dict):
                continue
            file = _video_file(row.get("src"), expected)
            mime = str(row.get("type", "")).lower()
            if not file or file[1] not in EXTS.values() or not mime.startswith("video/") or mime.split(";", 1)[0].strip() != file[1]:
                continue
            codec = (mime + " " + str(row.get("transcodekey", ""))).lower()
            avc = any(c in codec for c in ("avc1", "h264"))
            height = _integer(row.get("height"))
            if (prefer_avc and not avc) or (height_limit and not 0 < height <= height_limit):
                continue
            candidates.append((not avc, not 0 < height <= 1080, -height, file, 0))
    if not prefer_avc and not height_limit and original[1] in EXTS.values():
        candidates.append((True, True, 0, original, _integer(info.get("size"))))
    if not candidates:
        raise PublicDomainVideoUnavailable("No compatible, public-domain video rendition was verified.")
    _, _, neg_height, (url, mime), size = min(candidates)
    return {"ok": True, "url": url, "video_url": "", "audio_url": "", "mime_type": mime,
            "title": expected, "mode": "direct", "resolution_path": "commons_verified_public_domain",
            "provider_id": "wikimedia-commons", "content_length": size, "height": -neg_height,
            "duration": _integer(info.get("duration")), "license": rights[0], "license_url": rights[1],
            "source_url": "https://" + COMMONS + "/wiki/" + quote(title.replace(" ", "_"), safe=""),
            "http_headers": {"User-Agent": "Mobster/1.0 (public-domain video playback)"}, "subtitles": []}


def _commons_api(params, timeout=7):
    request = Request("https://" + COMMONS + "/w/api.php?" + urlencode(params),
                      headers={"Accept": "application/json", "User-Agent": "Mobster/1.0 (public-domain video metadata)"})
    try:
        with urlopen(request, timeout=timeout) as response:
            final = _parts(response.geturl())
            if not _clean_https(final, COMMONS) or final.path != "/w/api.php":
                raise PublicDomainVideoUnavailable("Publisher metadata redirected outside its API.")
            data = response.read(2 * 1024 * 1024 + 1)
        if len(data) > 2 * 1024 * 1024:
            raise PublicDomainVideoUnavailable("Publisher metadata exceeded the limit.")
        payload = json.loads(data)
        if not isinstance(payload, dict) or payload.get("error"):
            raise PublicDomainVideoUnavailable("Publisher metadata is temporarily unavailable.")
        return payload
    except PublicDomainVideoUnavailable:
        raise
    except Exception as exc:
        raise PublicDomainVideoUnavailable("Could not verify the publisher's file metadata.") from exc


def _video_info(titles, timeout=7):
    return _commons_api({"action": "query", "prop": "videoinfo", "titles": "|".join(titles),
                        "viprop": "url|size|mime|mediatype|extmetadata|derivatives",
                        "viextmetadatalanguage": "en", "viextmetadatafilter": "LicenseShortName|LicenseUrl|License|UsageTerms|Copyrighted|Restrictions|Credit",
                        "format": "json", "formatversion": 2}, timeout)


def resolve_commons_public_domain_video(url, prefer_avc=False, height_limit=0):
    title = _canonical_title(url)
    return select_public_domain_video(_video_info([title]), title, prefer_avc, height_limit)


def youtube_source_family(url):
    p = _parts(url)
    if not p or not p.hostname:
        return False
    host = p.hostname.lower().rstrip(".")
    return any(host == domain or host.endswith("." + domain) for domain in
               ("youtube.com", "youtu.be", "youtube-nocookie.com", "googlevideo.com"))


def exact_youtube_video_id(url):
    p = _parts(url)
    if not p or p.hostname not in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"):
        return None
    if not _clean_https(p, p.hostname):
        return None
    if p.hostname == "youtu.be":
        video_id = p.path.strip("/")
    elif p.path == "/watch":
        ids = parse_qs(p.query).get("v", [])
        video_id = ids[0] if len(ids) == 1 else ""
    else:
        m = re.fullmatch(r"/(?:shorts|embed)/([A-Za-z0-9_-]{11})/?", p.path)
        video_id = m.group(1) if m else ""
    return video_id if re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) else None


class _CreditLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            for name, value in attrs:
                if name == "href":
                    identity = exact_youtube_video_id(value)
                    if identity:
                        self.ids.add(identity)


def _explicit_credit_matches(page, video_id):
    infos = page.get("videoinfo")
    if not isinstance(infos, list) or len(infos) != 1 or not isinstance(infos[0], dict):
        return False
    metadata = infos[0].get("extmetadata") or {}
    if not isinstance(metadata, dict):
        return False
    links = _CreditLinks()
    links.feed(_metadata_value(metadata, "Credit")[:24000])
    return links.ids == {video_id}


def resolve_youtube_public_domain_mirror(url, prefer_avc=False, height_limit=0):
    """Find an exact, expressly public-domain copy on Commons, never on YouTube.

    Only a structured file license and an exact credit hyperlink count. Search
    titles/descriptions and YouTube's CC label do not establish this identity.
    """
    identity = exact_youtube_video_id(url)
    if not identity:
        raise PublicDomainVideoUnavailable("No exact public YouTube video identity to verify.")
    search = _commons_api({"action": "query", "list": "search", "srsearch": 'filetype:video insource:"' + identity + '"',
                          "srnamespace": 6, "srlimit": 8, "srprop": "", "format": "json", "formatversion": 2}, 7)
    titles = []
    for row in (search.get("query") or {}).get("search") or []:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title", "")).replace("_", " ")
        try:
            canonical = _canonical_title("https://" + COMMONS + "/wiki/" + quote(title, safe=""))
        except PublicDomainVideoUnavailable:
            continue
        if canonical not in titles:
            titles.append(canonical)
    if not titles:
        raise PublicDomainVideoUnavailable("No verified public-domain copy of this YouTube video was found.")
    pages = (_video_info(titles[:8], 7).get("query") or {}).get("pages", [])
    if not isinstance(pages, list):
        raise PublicDomainVideoUnavailable("Publisher returned invalid mirror metadata.")
    results = []
    for page in pages:
        if not isinstance(page, dict) or not _explicit_credit_matches(page, identity):
            continue
        title = str(page.get("title", "")).replace("_", " ")
        if title not in titles:
            continue
        try:
            result = select_public_domain_video({"query": {"pages": [page]}}, title, prefer_avc, height_limit)
        except PublicDomainVideoUnavailable:
            continue
        results.append(result)
    if not results:
        raise PublicDomainVideoUnavailable("No exact, license-verified public-domain copy is available.")
    # Multiple re-encodes of the same credited video are acceptable only if
    # their reported durations agree. Never select a conflicting edit by title.
    if len(results) > 1:
        durations = [r["duration"] for r in results]
        if min(durations) <= 0 or max(durations) - min(durations) > 1:
            raise PublicDomainVideoUnavailable("Multiple conflicting copies were found; open a specific Commons file.")
    result = sorted(results, key=lambda r: (r["mime_type"] != "video/mp4", -r["height"], r["source_url"]))[0]
    return {**result, "original_source_url": "https://www.youtube.com/watch?v=" + identity,
            "resolution_path": "commons_verified_youtube_mirror"}


def resolve_public_domain_source(url, prefer_avc=False, height_limit=0):
    if youtube_source_family(url):
        return resolve_youtube_public_domain_mirror(url, prefer_avc, height_limit)
    return resolve_commons_public_domain_video(url, prefer_avc, height_limit)
