"""Canonical identities for known video search-result URL formats.

No network access; these are discovery hints, not validation or playback grants.
"""
import re
from urllib.parse import parse_qsl, urlsplit

_YOUTUBE = {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be'}
_VIDEO_ID = re.compile(r'[A-Za-z0-9_-]{11}')


def canonical_youtube_watch(value):
    """Recognize only a single public video identity; discard tracking."""
    if not isinstance(value, str) or not 1 <= len(value) <= 2048:
        return None
    if any(c.isspace() or ord(c) < 32 or c == chr(92) for c in value):
        return None
    try:
        p = urlsplit(value)
        if p.scheme != 'https' or p.netloc not in _YOUTUBE or p.fragment or '%' in p.path:
            return None
        pairs = parse_qsl(p.query, keep_blank_values=True, strict_parsing=True, max_num_fields=12)
    except ValueError:
        return None
    if len({k for k, _ in pairs}) != len(pairs):
        return None
    if any(k != 'v' and k != 'si' and not k.startswith('utm_') for k, _ in pairs):
        return None
    values = dict(pairs)
    if p.netloc == 'youtu.be':
        match = re.fullmatch(r'/([A-Za-z0-9_-]{11})/?', p.path)
    elif p.path == '/watch':
        video = values.get('v', '')
        return 'https://www.youtube.com/watch?v=' + video if _VIDEO_ID.fullmatch(video) else None
    else:
        match = re.fullmatch(r'/(?:shorts|live)/([A-Za-z0-9_-]{11})/?', p.path)
    if match and 'v' not in values:
        return 'https://www.youtube.com/watch?v=' + match.group(1)
    return None
