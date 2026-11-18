import json
import os
from yt_dlp import YoutubeDL

def analyze(url):
    url = (url or "").strip()
    if not url.startswith(("https://", "http://")):
        raise ValueError("Enter a valid http or https URL.")

    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
    }
    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=False)

    formats = []
    for item in info.get("formats", []):
        # First version intentionally offers only formats containing both
        # audio and video. Separate streams need an FFmpeg integration.
        if item.get("vcodec") in (None, "none") or item.get("acodec") in (None, "none"):
            continue
        if not item.get("format_id"):
            continue
        size = item.get("filesize") or item.get("filesize_approx")
        formats.append({
            "format_id": str(item["format_id"]),
            "ext": item.get("ext") or "video",
            "resolution": item.get("resolution") or (
                str(item.get("height")) + "p" if item.get("height") else "Unknown"
            ),
            "height": item.get("height") or 0,
            "filesize": size or 0,
            "format_note": item.get("format_note") or "",
        })

    formats.sort(key=lambda f: (f["height"], f["filesize"]), reverse=True)
    return json.dumps({
        "title": info.get("title") or "Video",
        "extractor": info.get("extractor_key") or info.get("extractor") or "yt-dlp",
        "formats": formats,
    })

def download(url, format_id, output_dir):
    os.makedirs(output_dir, exist_ok=True)
    options = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "format": str(format_id),
        "outtmpl": os.path.join(output_dir, "%(title).120s [%(id)s].%(ext)s"),
        "restrictfilenames": True,
        "overwrites": True,
    }
    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
        path = ydl.prepare_filename(info)
    if not os.path.isfile(path):
        # Some extractors adjust the final extension after downloading.
        base, _ = os.path.splitext(path)
        candidates = [base + "." + (info.get("ext") or "mp4")]
        path = next((p for p in candidates if os.path.isfile(p)), path)
    if not os.path.isfile(path):
        raise RuntimeError("Download finished but the output file could not be located.")
    return json.dumps({"path": path, "title": info.get("title") or "Video"})
