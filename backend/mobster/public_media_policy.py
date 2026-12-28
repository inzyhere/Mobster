"""Supported public media and publication terms, independent of scanners."""
EXTENSIONS = {
    "image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp",
    "video/mp4": "mp4", "video/webm": "webm", "video/x-matroska": "mkv",
    "video/quicktime": "mov", "video/mp2t": "ts", "video/mpeg": "mpg",
    "video/x-flv": "flv", "video/x-msvideo": "avi", "video/3gpp": "3gp", "video/3gpp2": "3g2",
    "audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/flac": "flac",
    "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/aac": "aac",
    "audio/wav": "wav", "audio/amr": "amr", "audio/amr-wb": "awb",
}
MEDIA = set(EXTENSIONS)
AUDIO = {mime for mime in MEDIA if mime.startswith("audio/")}
VIDEO = {mime for mime in MEDIA if mime.startswith("video/")}
STATEMENT = "2026-12-13-self-attested"

# Distinguish private, explicitly opted-in profile photos from ordinary uploads.
AVATAR_STATEMENT = "2026-12-27-profile-avatar-self-attested"
