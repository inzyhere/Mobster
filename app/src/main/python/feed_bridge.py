import json
import yt_dlp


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


def search_videos(query, limit=24):
    query = (query or "").strip() or "popular videos"
    limit = max(1, min(int(limit or 24), 30))
    providers = [
        ("ytsearch", "YouTube"),
        ("scsearch", "SoundCloud"),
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
                "playlistend": max(4, limit // len(providers)),
                "noplaylist": False,
            }
            with yt_dlp.YoutubeDL(options) as ydl:
                result = ydl.extract_info(
                    "%s%d:%s" % (prefix, max(4, limit // len(providers)), query),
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
                platform = "YouTube" if "youtube" in str(extractor).lower() else (
                    "SoundCloud" if "soundcloud" in str(extractor).lower() else str(extractor)
                )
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
    videos.sort(key=lambda item: (item.get("platform") or "", item.get("title") or ""))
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
