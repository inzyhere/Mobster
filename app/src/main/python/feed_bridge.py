import json
import yt_dlp
from urllib.parse import urlparse


def _platform_name(url, extractor, fallback):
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
        (("soundcloud.com",), "SoundCloud"),
        (("reddit.com", "redd.it"), "Reddit"),
        (("x.com", "twitter.com"), "X"),
        (("rumble.com",), "Rumble"),
        (("twitch.tv",), "Twitch"),
    ]
    for hosts, label in domains:
        if any(host == domain or host.endswith("." + domain) for domain in hosts):
            return label
    name = str(extractor or "").lower()
    if "soundcloud" in name:
        return "SoundCloud"
    if "youtube" in name:
        return "YouTube"
    return fallback or "Web video"


def _entry_thumbnail(entry, video_id, extractor):
    thumbnail = entry.get("thumbnail") or ""
    if not thumbnail:
        thumbnails = entry.get("thumbnails") or []
        if thumbnails:
            thumbnail = thumbnails[-1].get("url") or thumbnails[0].get("url") or ""
    extractor_name = str(extractor or "").lower()
    if not thumbnail and "youtube" in extractor_name and video_id:
        thumbnail = "https://i.ytimg.com/vi/%s/hqdefault.jpg" % video_id
    return thumbnail


def search_videos(query, limit=24, page=0):
    query = (query or "").strip() or "popular videos"
    limit = max(1, min(int(limit or 24), 30))
    page = max(0, int(page or 0))
    per_source = max(4, limit // 3)
    providers = [
        ("ytsearch", "YouTube"),
        ("yvsearch", "Yahoo Videos"),
        ("gvsearch", "Web video"),
    ]
    videos = []
    seen = set()
    errors = []
    for prefix, fallback_name in providers:
        try:
            options = {
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "extract_flat": "in_playlist",
                "playliststart": page * per_source + 1,
                "playlistend": (page + 1) * per_source,
                "noplaylist": False,
            }
            with yt_dlp.YoutubeDL(options) as ydl:
                result = ydl.extract_info(
                    "%s%d:%s" % (prefix, per_source, query),
                    download=False,
                )
            for entry in result.get("entries") or []:
                if not entry:
                    continue
                video_id = str(entry.get("id") or "")
                url = (entry.get("webpage_url") or entry.get("original_url")
                       or entry.get("url") or "")
                if not url.startswith(("https://", "http://")) and video_id:
                    if prefix == "ytsearch":
                        url = "https://www.youtube.com/watch?v=" + video_id
                    else:
                        continue
                if not url.startswith(("https://", "http://")) or url in seen:
                    continue
                seen.add(url)
                extractor = entry.get("extractor_key") or entry.get("extractor") or fallback_name
                platform = _platform_name(url, extractor, fallback_name)
                videos.append({
                    "id": video_id or url,
                    "title": entry.get("title") or "Untitled video",
                    "url": url,
                    "thumbnail": _entry_thumbnail(entry, video_id, extractor),
                    "uploader": entry.get("uploader") or entry.get("channel") or "",
                    "duration": int(entry.get("duration") or 0),
                    "platform": platform or fallback_name,
                })
        except Exception as exc:
            errors.append("%s: %s" % (fallback_name, str(exc)[:180]))

    # Interleave providers so one source cannot dominate the first screen.
    # Round-robin by source to mix platforms in the feed.
    grouped = {}
    for item in videos:
        grouped.setdefault(item.get("platform") or "Video", []).append(item)
    mixed = []
    while any(grouped.values()):
        for source in list(grouped):
            if grouped[source]:
                mixed.append(grouped[source].pop(0))
    videos = mixed
    if not videos and errors:
        return json.dumps({
            "ok": False,
            "query": query,
            "error": "Video search is temporarily unavailable. " + " | ".join(errors),
            "videos": [],
        })
    return json.dumps({
        "ok": True,
        "query": query,
        "videos": videos[:limit],
        "sources": sorted(set(item["platform"] for item in videos)),
    })



def resolve_playback_url(page_url):
    """Resolve a public page to a direct playable media URL when the extractor exposes one."""
    try:
        options = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True}
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(page_url, download=False)
        formats = info.get("formats") or []
        # Native playback needs a self-contained audio+video stream.
        candidates = [
            item for item in formats
            if item.get("url")
            and item.get("vcodec") not in (None, "none")
            and item.get("acodec") not in (None, "none")
        ]
        if candidates:
            candidates.sort(key=lambda item: (
                item.get("height") or 0,
                item.get("tbr") or 0
            ), reverse=True)
            direct = candidates[0].get("url")
        elif info.get("url") and info.get("acodec") not in (None, "none"):
            direct = info.get("url")
        else:
            direct = ""
        return json.dumps({"ok": bool(direct), "url": direct or "",
                           "title": info.get("title") or "",
                           "error": "" if direct else "No combined audio-and-video stream was exposed for native playback."})
    except Exception as exc:
        return json.dumps({"ok": False, "url": "", "error": str(exc)[:240]})
