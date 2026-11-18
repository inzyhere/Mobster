import json
import os
import re
from urllib.parse import urlsplit
import yt_dlp
from yt_dlp import YoutubeDL


class DiagnosticLogger:
    def __init__(self):
        self.messages = []

    def debug(self, message):
        self._add("debug", message)

    def warning(self, message):
        self._add("warning", message)

    def error(self, message):
        self._add("error", message)

    def _add(self, level, message):
        message = str(message).strip()
        if not message:
            return
        # Keep useful extractor details without exposing signed URL query strings.
        message = re.sub(
            r"(https?://[^\s?]+)\?[^\s]+",
            r"\1?[query redacted]",
            message
        )
        self.messages.append(level.upper() + ": " + message)
        self.messages = self.messages[-12:]


def analyze(url):
    url = (url or "").strip()
    if not url.startswith(("https://", "http://")):
        return json.dumps({
            "ok": False,
            "error": "Enter a valid http or https URL.",
            "diagnostics": "The supplied text is not an HTTP or HTTPS URL.",
            "yt_dlp_version": yt_dlp.version.__version__,
        })

    logger = DiagnosticLogger()
    try:
        options = {
            "quiet": True,
            "no_warnings": False,
            "skip_download": True,
            "noplaylist": True,
            "verbose": True,
            "logger": logger,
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
            "ok": True,
            "title": info.get("title") or "Video",
            "extractor": info.get("extractor_key") or info.get("extractor") or "yt-dlp",
            "formats": formats,
            "yt_dlp_version": yt_dlp.version.__version__,
        })
    except Exception as exc:
        try:
            host = urlsplit(url).hostname or "unknown host"
        except Exception:
            host = "unknown host"
        details = logger.messages[-8:]
        if not details:
            details = ["yt-dlp did not provide additional extractor log details."]
        return json.dumps({
            "ok": False,
            "error": str(exc) or exc.__class__.__name__,
            "diagnostics": "\n".join(details),
            "host": host,
            "yt_dlp_version": yt_dlp.version.__version__,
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
