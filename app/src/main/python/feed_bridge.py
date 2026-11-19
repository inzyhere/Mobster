import json
import yt_dlp

def search_videos(query, limit=12):
    query = (query or "").strip() or "popular videos"
    limit = max(1, min(int(limit or 12), 30))
    options = {"quiet": True, "no_warnings": True, "skip_download": True,
               "extract_flat": "in_playlist", "playlistend": limit, "noplaylist": False}
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            result = ydl.extract_info("ytsearch%d:%s" % (limit, query), download=False)
        videos = []
        for entry in result.get("entries") or []:
            if not entry:
                continue
            video_id = str(entry.get("id") or "")
            url = entry.get("webpage_url") or entry.get("original_url") or entry.get("url") or ""
            if video_id and (not url or url.startswith("https://www.youtube.com/")):
                url = "https://www.youtube.com/watch?v=" + video_id
            if not url.startswith(("https://", "http://")):
                continue
            videos.append({"id": video_id or url, "title": entry.get("title") or "Untitled video",
                           "url": url, "thumbnail": entry.get("thumbnail") or "",
                           "uploader": entry.get("uploader") or entry.get("channel") or "",
                           "duration": int(entry.get("duration") or 0),
                           "platform": entry.get("extractor_key") or "YouTube"})
        return json.dumps({"ok": True, "query": query, "videos": videos})
    except Exception as exc:
        return json.dumps({"ok": False, "query": query, "error": str(exc), "videos": []})
