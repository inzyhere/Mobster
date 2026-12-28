"""Canonical identities for known video search-result URL formats.

No network access; these are discovery hints, not validation or playback grants.
"""
import re
from urllib.parse import parse_qsl, urljoin, urlsplit

from .video_search import public_url, document_page, watch_page, video_navigation_url

_YOUTUBE = {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be'}
_YOUTUBE_EMBED = (_YOUTUBE - {'youtu.be'}) | {'youtube-nocookie.com','www.youtube-nocookie.com'}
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


_CAMPAIGN = frozenset({'utm_source','utm_medium','utm_campaign','utm_content',
                       'utm_term','utm_id','fbclid','gclid'})


def resolve_watch_anchor(page, href):
    """Resolve one bounded anchor before the caller's watch URL policy."""
    if (not isinstance(href, str) or not 1 <= len(href) <= 2048 or chr(92) in href
            or any(c.isspace() or ord(c) < 32 for c in href)):
        return None
    try:
        return urljoin(page, href)
    except ValueError:
        return None


def discovery_hint_url(value):
    """Drop only a complete tracking-only query before normal URL admission.

    Keep all other input unchanged for the existing fail-closed checks.
    Never use this for publisher evidence, redirects or stream links.
    """
    canonical = canonical_youtube_watch(value)
    if canonical:
        return canonical
    if (not isinstance(value,str) or '?' not in value or len(value)>2048
            or '#' in value or ';' in value or chr(92) in value
            or any(c.isspace() or ord(c)<32 for c in value)):
        return value
    try:
        p = urlsplit(value)
        if p.scheme!='https' or metadata_only_origin(value):
            return value
        pairs = parse_qsl(p.query, keep_blank_values=True,
                          strict_parsing=True, max_num_fields=len(_CAMPAIGN))
    except ValueError:
        return value
    names = {name for name,_ in pairs}
    if names and names<=_CAMPAIGN and len(names)==len(pairs):
        return value.partition('?')[0]
    return value


def _player_location(parts):
    host=parts.hostname
    return (host in ('player.vimeo.com','geo.dailymotion.com')
            or host in ('www.dailymotion.com','dailymotion.com',
                        'www.youtube-nocookie.com','youtube-nocookie.com',
                        'www.youtube.com','youtube.com','m.youtube.com')
            and parts.path.casefold().startswith('/embed/'))


def discovery_link_url(value):
    """Normalize an outbound lead, never the publisher page being observed."""
    if isinstance(value,str) and len(value)<=2048:
        try:
            if _player_location(urlsplit(value)):
                # Do not strip arbitrary parameters and then reinterpret
                # an ambiguous player as an ordinary public page.
                return canonical_public_embed_watch(value)
        except ValueError:
            return None
    return discovery_hint_url(value)


def canonical_public_embed_watch(value):
    """Resolve an explicit single-video embed to a watch identity.

    Never fetch player URLs or accept private hashes, session tokens,
    playlists, redirects or arbitrary iframe origins. Optional identity
    adapters supplement generic publisher-declared watch links and do not
    define which publishers the engine can crawl or serve.
    """
    if not isinstance(value, str) or not 1 <= len(value) <= 2048:
        return None
    if any(c.isspace() or ord(c) < 32 or c == chr(92) for c in value):
        return None
    try:
        p = urlsplit(value)
        if p.scheme != 'https' or p.fragment or '%' in p.path:
            return None
        pairs = parse_qsl(p.query, keep_blank_values=True,
                          strict_parsing=True, max_num_fields=12)
    except ValueError:
        return None
    # Accept a single explicit video ID in the publisher's legacy and
    # current iframe formats. Do not send a player request, accept private
    # IDs, or infer a video from a playlist or a player configuration.
    if p.netloc == 'geo.dailymotion.com':
        if (re.fullmatch(r'/player/[A-Za-z0-9]{3,20}\.html',p.path)
                and re.fullmatch(r'video=x[a-z0-9]{5,15}',p.query)):
            return 'https://www.dailymotion.com/video/'+p.query[6:]
        return None
    if p.netloc == 'www.dailymotion.com' and not p.query:
        match=re.fullmatch(r'/embed/video/(x[a-z0-9]{5,15})/?',p.path)
        if match:
            return 'https://www.dailymotion.com/video/'+match.group(1)
    # Strip only recognized presentation or sharing settings, never identity,
    # access or session parameters (including Vimeo unlisted h hashes).
    flags = {'autoplay', 'mute', 'muted', 'controls', 'rel', 'playsinline',
             'modestbranding', 'fs', 'loop', 'title', 'byline', 'portrait', 'dnt'}
    times = {'start', 'end'}
    if len({k for k, _ in pairs}) != len(pairs) or any(
            not (k in flags and v in ('0', '1') or
                 k in times and re.fullmatch(r'[0-9]{1,6}', v) or
                 k == 'si' and p.netloc in _YOUTUBE_EMBED and re.fullmatch(r'[A-Za-z0-9_-]{8,64}',v) or
                 k == 'feature' and v == 'oembed' or
                 k == 'wmode' and v == 'opaque')
            for k, v in pairs):
        return None
    if p.netloc in _YOUTUBE_EMBED:
        match = re.fullmatch(r'/embed/([A-Za-z0-9_-]{11})/?', p.path)
        if match:
            return canonical_youtube_watch('https://www.youtube.com/watch?v='+match.group(1))
    if p.netloc == 'player.vimeo.com':
        match = re.fullmatch(r'/video/([0-9]{1,20})/?', p.path)
        if match:
            return 'https://vimeo.com/'+match.group(1)
    return None


PLAYER_META_KEYS = frozenset({'og:video','og:video:url','og:video:secure_url','twitter:player'})


def declared_player_watch(players):
    """Only unambiguous public identities can become child nominations."""
    watch = None
    for player in players:
        candidate = canonical_public_embed_watch(player)
        if not candidate or (watch and watch != candidate):
            return None
        watch = candidate
    return watch


def metadata_only_origin(value):
    """Existing integration policy: YouTube public metadata, never HTML crawl."""
    try:
        host=urlsplit(value).hostname or ''
    except ValueError:
        return False
    return host in ('youtube.com','youtu.be') or host.endswith('.youtube.com')


def html_origin_predicate(column='origin'):
    """Equivalent SQL gate for the two existing persistent schedulers.

    Column is a fixed internal identifier, never supplied by a request.
    """
    if column not in ('origin','s.origin'):
        raise ValueError('invalid origin column')
    return (f"{column} NOT IN ('https://youtube.com','https://youtu.be')"
            f" AND right({column},12)<>'.youtube.com'")


def watch_target(url, *, metadata_evidence=False):
    """Never put arbitrary query strings, session paths or player URLs in the queue."""
    if (not public_url(url) or document_page(url) or video_navigation_url(url)
            or (not metadata_evidence and not watch_page(url))):
        return False
    p = urlsplit(url)
    if p.hostname in {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be'}:
        # Keep existing query-free single-video targets valid. For watch
        # query strings accept only the normalized public video identity.
        canonical = canonical_youtube_watch(url)
        return bool(canonical and (not p.query or canonical == url))
    return plain_page(url)


def plain_page(url, *, root=False):
    """Shared safe HTTPS path boundary for document and watch crawl hints."""
    if not public_url(url):
        return False
    p=urlsplit(url)
    return (not _player_location(p) and not p.fragment and not p.query and (root or p.path not in ('', '/'))
            and p.netloc == p.hostname and len(p.hostname) <= 253 and len(url.encode()) <= 2048
            and (p.path in ('', '/') and root or re.fullmatch(r'/[\w./~-]+', p.path) is not None)
            and not set(p.path.split('/')) & {'.', '..'}
            and not p.path.lower().endswith(('.mp4', '.webm', '.m3u8', '.mpd', '.pdf', '.jpg', '.jpeg', '.png', '.gif', '.webp', '.svg', '.zip', '.exe', '.apk', '.mp3', '.mov', '.mkv', '.ogg', '.wav', '.aac', '.m4a', '.flac', '.avi', '.xml', '.json')))
