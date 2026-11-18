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


def _js_runtime_options(qjs_path):
    # QuickJS is shipped in Android's nativeLibraryDir by the CI workflow.
    # yt-dlp invokes it as an executable to run its external-JS challenge solver.
    if qjs_path and os.path.isfile(qjs_path):
        return {"js_runtimes": {"quickjs": {"path": qjs_path}}}
    # Do not silently assume a desktop Deno/Node runtime exists on Android.
    return {"js_runtimes": {}}


def analyze(url, qjs_path=None):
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
        options.update(_js_runtime_options(qjs_path))
        with YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)

        formats = []
        raw_formats = info.get("formats", [])

        # Keep native combined formats when the site provides them.
        for item in raw_formats:
            if item.get("vcodec") in (None, "none") or item.get("acodec") in (None, "none"):
                continue
            if not item.get("format_id"):
                continue
            size = item.get("filesize") or item.get("filesize_approx") or 0
            formats.append({
                "format_id": str(item["format_id"]),
                "ext": item.get("ext") or "video",
                "resolution": item.get("resolution") or (
                    str(item.get("height")) + "p" if item.get("height") else "Unknown"
                ),
                "height": item.get("height") or 0,
                "filesize": size,
                "format_note": item.get("format_note") or "",
                "separate": False,
            })

        if info.get("has_drm") or info.get("is_drm") or any(
            item.get("has_drm") or item.get("drm_family") for item in raw_formats
        ):
            return json.dumps({
                "ok": False,
                "error": "This stream is DRM-protected. Vidzap cannot download DRM-protected media.",
                "diagnostics": "The extractor identified a DRM-protected stream.",
                "host": urlsplit(url).hostname or "unknown host",
                "yt_dlp_version": yt_dlp.version.__version__,
            })

        # Adaptive services publish video-only and audio-only renditions.
        # Pair each video rendition with the highest-quality audio track that
        # produces a sensible output container; FFmpeg performs a stream-copy mux.
        audio_only = [
            item for item in raw_formats
            if item.get("vcodec") in (None, "none")
            and item.get("acodec") not in (None, "none")
            and item.get("format_id")
        ]
        video_only = [
            item for item in raw_formats
            if item.get("vcodec") not in (None, "none")
            and item.get("acodec") in (None, "none")
            and item.get("format_id")
        ]

        def merge_container(video, audio):
            video_codec = str(video.get("vcodec") or "").lower()
            audio_codec = str(audio.get("acodec") or "").lower()
            video_ext = str(video.get("ext") or "").lower()
            audio_ext = str(audio.get("ext") or "").lower()
            mp4_video = video_codec.startswith(("avc", "h264", "hev", "hvc", "av01")) or video_ext in ("mp4", "m4v", "mov")
            aac_audio = audio_codec.startswith(("mp4a", "aac")) or audio_ext in ("m4a", "mp4")
            webm_video = video_codec.startswith(("vp8", "vp9", "av01")) or video_ext == "webm"
            webm_audio = audio_codec.startswith(("opus", "vorbis")) or audio_ext == "webm"
            if mp4_video and aac_audio:
                return "mp4"
            if webm_video and webm_audio:
                return "webm"
            return "mkv"

        separate_formats = []
        if audio_only:
            for video in video_only:
                audio = max(
                    audio_only,
                    key=lambda item: (
                        merge_container(video, item) != "mkv",
                        item.get("abr") or 0,
                        item.get("asr") or 0,
                        item.get("filesize") or item.get("filesize_approx") or 0,
                    ),
                )
                video_size = video.get("filesize") or video.get("filesize_approx") or 0
                audio_size = audio.get("filesize") or audio.get("filesize_approx") or 0
                height = video.get("height") or 0
                output_ext = merge_container(video, audio)
                separate_formats.append({
                    "format_id": str(video["format_id"]) + "::" + str(audio["format_id"]) + "::" + output_ext,
                    "video_format_id": str(video["format_id"]),
                    "audio_format_id": str(audio["format_id"]),
                    "ext": output_ext,
                    "resolution": video.get("resolution") or (
                        str(height) + "p" if height else "Unknown"
                    ),
                    "height": height,
                    "filesize": video_size + audio_size,
                    "format_note": "Best compatible audio + video · merged to " + output_ext.upper(),
                    "separate": True,
                })
        formats.extend(separate_formats)

        # Offer audio-only formats as ordinary playable audio files too.
        for item in raw_formats:
            if item.get("vcodec") not in (None, "none"):
                continue
            if item.get("acodec") in (None, "none") or not item.get("format_id"):
                continue
            size = item.get("filesize") or item.get("filesize_approx") or 0
            bitrate = item.get("abr") or 0
            formats.append({
                "format_id": str(item["format_id"]),
                "ext": item.get("ext") or "m4a",
                "resolution": "Audio only" + (f" · {int(bitrate)} kbps" if bitrate else ""),
                "height": 0,
                "filesize": size,
                "format_note": "Audio only",
                "separate": False,
            })

        # Prefer higher resolutions while keeping combined, merged and audio-only
        # entries in one quality list.
        formats.sort(key=lambda f: (f["height"], f["filesize"]), reverse=True)
        default_candidate = max(
            separate_formats,
            key=lambda item: (item["height"], item["filesize"]),
            default=None,
        )
        if default_candidate is None:
            default_candidate = max(
                (item for item in formats if not item.get("separate") and item["height"] > 0),
                key=lambda item: (item["height"], item["filesize"]),
                default=(formats[0] if formats else None),
            )
        subtitle_languages = sorted(
            set((info.get("subtitles") or {}).keys()) |
            set((info.get("automatic_captions") or {}).keys())
        )
        chapters = []
        for chapter in info.get("chapters") or []:
            chapters.append({
                "start_time": chapter.get("start_time") or 0,
                "title": chapter.get("title") or "Chapter",
            })

        return json.dumps({
            "ok": True,
            "title": info.get("title") or "Video",
            "thumbnail": info.get("thumbnail") or "",
            "duration": info.get("duration") or 0,
            "uploader": info.get("uploader") or info.get("channel") or "",
            "extractor": info.get("extractor_key") or info.get("extractor") or "yt-dlp",
            "subtitle_languages": subtitle_languages,
            "chapters": chapters,
            "formats": formats,
            "default_format_id": default_candidate.get("format_id") if default_candidate else "",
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
        error_text = str(exc) or exc.__class__.__name__
        diagnostic_text = "\n".join(details)
        lower_error = (error_text + "\n" + diagnostic_text).lower()
        drm_terms = ("widevine", "playready", "fairplay", "drm-protected", "drm protected", "encrypted media extensions")
        if any(term in lower_error for term in drm_terms):
            error_text = "This stream appears to be DRM-protected. Vidzap cannot download DRM-protected media."
        elif any(term in lower_error for term in ("po token", "potoken", "proof of origin")):
            error_text = "YouTube requires a Proof-of-Origin token for this request. Vidzap's automatic PO-token provider is not configured yet; try another public video or retry later."
        return json.dumps({
            "ok": False,
            "error": error_text,
            "diagnostics": diagnostic_text,
            "host": host,
            "yt_dlp_version": yt_dlp.version.__version__,
        })


def _progress_hook(progress_path, control_path):
    def hook(data):
        if os.path.isfile(control_path):
            try:
                with open(control_path, 'r', encoding='utf-8') as control:
                    if control.read().strip() == 'pause':
                        raise yt_dlp.utils.DownloadError('VIDZAP_PAUSE_REQUESTED')
            except OSError:
                pass
        if data.get('status') == 'downloading':
            total = data.get('total_bytes') or data.get('total_bytes_estimate') or 0
            downloaded = data.get('downloaded_bytes') or 0
            percent = int(downloaded * 100 / total) if total else 0
            speed = data.get('speed') or 0
            payload = {'percent': max(0, min(percent, 99)), 'speed': ('%.1f MB/s' % (speed / 1048576)) if speed else ''}
            try:
                with open(progress_path + '.tmp', 'w', encoding='utf-8') as stream:
                    json.dump(payload, stream)
                os.replace(progress_path + '.tmp', progress_path)
            except OSError:
                pass
    return hook

def _download_single_format(url, format_id, output_dir, suffix, progress_path=None, control_path=None, qjs_path=None):
    options = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "format": str(format_id),
        "outtmpl": os.path.join(
            output_dir, "%(title).100s [%(id)s] - " + suffix + ".%(ext)s"
        ),
        "restrictfilenames": True,
        "overwrites": True,
        "continuedl": True,
        "progress_hooks": [_progress_hook(progress_path, control_path)] if progress_path and control_path else [],
    }
    options.update(_js_runtime_options(qjs_path))
    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
        path = ydl.prepare_filename(info)
    if not os.path.isfile(path):
        base, _ = os.path.splitext(path)
        candidates = [
            base + "." + (info.get("ext") or "mp4"),
            path,
        ]
        path = next((candidate for candidate in candidates if os.path.isfile(candidate)), path)
    if not os.path.isfile(path):
        raise RuntimeError("A selected media stream downloaded but its file could not be located.")
    return path


def download(url, format_id, output_dir, progress_path=None, control_path=None, qjs_path=None):
    os.makedirs(output_dir, exist_ok=True)
    selected = str(format_id)

    # A virtual format ID represents compatible video/audio renditions plus
    # the output container chosen during analysis.
    if "::" in selected:
        parts = selected.split("::", 2)
        if len(parts) < 2 or not parts[0] or not parts[1]:
            raise RuntimeError("The selected separate-stream format is invalid.")
        video_id, audio_id = parts[0], parts[1]
        output_ext = parts[2] if len(parts) > 2 and parts[2] in ("mp4", "webm", "mkv") else "mp4"
        video_path = _download_single_format(url, video_id, output_dir, "video", progress_path, control_path, qjs_path)
        audio_path = _download_single_format(url, audio_id, output_dir, "audio", progress_path, control_path, qjs_path)
        return json.dumps({
            "needs_merge": True,
            "video_path": video_path,
            "audio_path": audio_path,
            "output_ext": output_ext,
            "title": os.path.basename(video_path),
        })

    options = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "format": selected,
        "outtmpl": os.path.join(output_dir, "%(title).120s [%(id)s].%(ext)s"),
        "restrictfilenames": True,
        "overwrites": True,
        "continuedl": True,
        "progress_hooks": [_progress_hook(progress_path, control_path)] if progress_path and control_path else [],
    }
    options.update(_js_runtime_options(qjs_path))
    try:
        with YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
            path = ydl.prepare_filename(info)
    except yt_dlp.utils.DownloadError as exc:
        if "VIDZAP_PAUSE_REQUESTED" in str(exc):
            return json.dumps({"ok": True, "paused": True})
        raise
    if not os.path.isfile(path):
        base, _ = os.path.splitext(path)
        candidates = [base + "." + (info.get("ext") or "mp4")]
        path = next((p for p in candidates if os.path.isfile(p)), path)
    if not os.path.isfile(path):
        raise RuntimeError("Download finished but the output file could not be located.")
    return json.dumps({"path": path, "title": info.get("title") or "Video"})
