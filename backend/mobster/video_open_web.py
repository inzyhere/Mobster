"""Bounded independent URL discovery from Common Crawl WAT metadata.

A snapshot is a source of candidate URLs, not current video or safety evidence.
Reuse the existing origin transport, verifier, and canonical PostgreSQL index.
No full archive download, raw query forwarding, playback grant, or provider
specific host allowlist. Disabled until the deployment's crawl policy is set.
"""
from datetime import datetime, timezone
from hashlib import sha256
import gzip
import io
import json
import logging
import re
from urllib.parse import urljoin, urlsplit
from urllib.request import Request

from .video_discovery_providers import Provider, _client
from .video_discovery_urls import canonical_youtube_watch
from .video_provider_admission import inspect_public_watch, persist_public_watch
from .video_watch import target
from .video_search import public_url, document_page, video_navigation_url

CATALOGUE = 'https://index.commoncrawl.org/collinfo.json'
DATA = 'https://data.commoncrawl.org/'
MAX_MANIFEST = 4 * 1024 * 1024
MAX_SAMPLE = 2 * 1024 * 1024
MAX_EXPANDED = 16 * 1024 * 1024


def read_prefix(url, limit, *, opener=None):
    request = Request(url, headers={'Range': 'bytes=0-' + str(limit-1),
                                    'User-Agent': 'MobsterVideoBot/1.0',
                                    'Accept-Encoding': 'identity'})
    with (opener or _client()).open(request, timeout=8) as response:
        return response.read(limit)


def choose_wat_paths(*, reader=read_prefix, now=None, samples=1):
    if type(samples) is not int or not 1 <= samples <= 8:
        raise ValueError('invalid WAT sample budget')
    catalogue = json.loads(reader(CATALOGUE, 512 * 1024))
    if not isinstance(catalogue, list):
        raise ValueError('invalid crawl catalogue')
    releases = sorted({x['id'] for x in catalogue if isinstance(x, dict)
                       and isinstance(x.get('id'), str)
                       and re.fullmatch(r'CC-MAIN-20\d{2}-\d{2}', x['id'])}, reverse=True)
    if not releases:
        return ()
    release = releases[0]
    raw = reader(DATA + 'crawl-data/' + release + '/wat.paths.gz', MAX_MANIFEST)
    paths = []
    pattern = re.compile(r'crawl-data/' + release + r'/segments/[0-9.]+/wat/[A-Za-z0-9.-]+\.wat\.gz')
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        total = 0
        while total < MAX_EXPANDED:
            try:
                line = stream.readline(1024)
            except EOFError:
                break
            if not line:
                break
            total += len(line)
            value = line.decode('ascii', errors='ignore').strip()
            if pattern.fullmatch(value):
                paths.append(value)
    paths = list(dict.fromkeys(paths))
    if not paths:
        return ()
    clock = now or datetime.now(timezone.utc)
    window = int(clock.timestamp()) // 21600
    offset = int.from_bytes(sha256(str(window).encode()).digest()[:8], 'big') % len(paths)
    # Spread reads across the manifest rather than repeatedly sampling its
    # neighbouring files. Distinct offsets even for a short manifest.
    count = min(samples, len(paths))
    return tuple(paths[(offset + i * len(paths) // count) % len(paths)]
                 for i in range(count))


def choose_wat(*, reader=read_prefix, now=None):
    paths = choose_wat_paths(reader=reader, now=now)
    return paths[0] if paths else None


def metadata_video_hint(page, html):
    """Snapshot head tags nominate a crawl seed, never a verified video."""
    if not public_url(page) or document_page(page) or video_navigation_url(page):
        return False
    p = urlsplit(page)
    if (p.query or p.fragment or p.path in ('', '/') or p.netloc != p.hostname
            or not re.fullmatch(r'/[\w./~-]+', p.path)
            or set(p.path.split('/')) & {'.', '..'}
            or p.path.lower().endswith(('.mp4', '.webm', '.m3u8', '.mpd', '.pdf', '.jpg', '.png'))):
        return False
    head = html.get('Head')
    metas = head.get('Metas') if isinstance(head, dict) else None
    if not isinstance(metas, list) or len(metas) > 256:
        return False
    tags = {}
    for meta in metas:
        if not isinstance(meta, dict):
            continue
        name = meta.get('property') or meta.get('name')
        value = meta.get('content')
        if not isinstance(name, str) or not isinstance(value, str):
            continue
        key = name.strip().lower()
        if key in ('robots', 'mobsterbot', 'mobstervideobot') and re.search(
                r'\b(noindex|none|nofollow|noarchive|nosnippet|noimageindex)\b', value.lower()):
            return False
        tags.setdefault(key, set()).add(value.strip())
    kinds = tags.get('og:type', set())
    if len(kinds) != 1 or next(iter(kinds)).lower() not in (
            'video.movie', 'video.episode', 'video.tv_show', 'video.other'):
        return False
    # Require corroborating video and thumbnail metadata, but do not
    # resolve or fetch the advertised media or image URLs.
    players = tags.get('og:video', set()) | tags.get('og:video:url', set()) | tags.get('og:video:secure_url', set())
    images = tags.get('og:image', set()) | tags.get('og:image:url', set()) | tags.get('og:image:secure_url', set())
    return any(public_url(x) for x in players) and any(public_url(x) for x in images)


def extract_urls(raw, *, limit=32):
    """Select distinct public watch hints fairly across hosts.

    Preserve the archive's ordering within each host, but rotate across
    hosts before taking second candidates. Never treat hints as reviews.
    """
    if type(limit) is not int or not 1 <= limit <= 128:
        raise ValueError('invalid candidate budget')
    hosts = {}
    consumed = 0
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        while consumed < MAX_EXPANDED and len(hosts) < 128:
            try:
                line = stream.readline(min(1024 * 1024, MAX_EXPANDED-consumed))
            except EOFError:
                break
            if not line:
                break
            consumed += len(line)
            if not line.startswith(b'{') or not line.endswith(b'\n'):
                continue
            try:
                envelope = json.loads(line)['Envelope']
                header = envelope['WARC-Header-Metadata']
                if header.get('WARC-Type') != 'response':
                    continue
                page = header['WARC-Target-URI']
                html = envelope['Payload-Metadata']['HTTP-Response-Metadata']['HTML-Metadata']
                if not isinstance(page, str) or not isinstance(html, dict):
                    continue
                candidates = [page]
                links = html.get('Links', [])
                if isinstance(links, list):
                    for link in links[:100]:
                        if (isinstance(link, dict) and link.get('path') == 'A@/href'
                                and isinstance(link.get('url'), str)
                                and 'nofollow' not in str(link.get('rel', '')).lower()):
                            candidates.append(urljoin(page, link['url']))
                for value in candidates:
                    url = canonical_youtube_watch(value) or value
                    if target(url) or (value == page and metadata_video_hint(page, html)):
                        host = urlsplit(url).hostname
                        if host not in hosts and len(hosts) >= 128:
                            break
                        bucket = hosts.setdefault(host, {})
                        if len(bucket) < 4:
                            bucket[url] = None
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
    selected = []
    groups = [tuple(bucket) for bucket in hosts.values()]
    for offset in range(4):
        for group in groups:
            if offset < len(group):
                selected.append(group[offset])
                if len(selected) == limit:
                    return tuple(selected)
    return tuple(selected)


def snapshot_candidates(*, reader=read_prefix, now=None, samples=1):
    """Acquire bounded seed hints across distinct WAT files, without DB writes."""
    paths = choose_wat_paths(reader=reader, now=now, samples=samples)
    hosts = {}
    failures = 0
    for path in paths:
        try:
            urls = extract_urls(reader(DATA + path, MAX_SAMPLE), limit=128 if samples > 1 else 32)
        except (OSError, ValueError, EOFError):
            failures += 1
            continue
        for url in urls:
            host = urlsplit(url).hostname
            if host not in hosts and len(hosts) >= 128:
                continue
            bucket = hosts.setdefault(host, {})
            if len(bucket) < 4:
                bucket[url] = None
    if paths and failures == len(paths):
        raise OSError('all WAT samples unavailable')
    result = []
    groups = [tuple(bucket) for bucket in hosts.values()]
    budget = 32 if samples == 1 else 128
    for i in range(4):
        for group in groups:
            if i < len(group):
                result.append(group[i])
                if len(result) == budget:
                    return tuple(result)
    return tuple(result)


def discover_once(connect, *, reader=read_prefix, verifier=inspect_public_watch):
    """Reserve one shared budget slot, then validate at most two origins."""
    from .video_demand import reserve
    with connect() as db:
        if not reserve(db, Provider('open-web-wat', lambda _: (), 21600)):
            return 0
    urls = snapshot_candidates(reader=reader)
    attempted = set()
    indexed = 0
    for url in urls:
        # Nonstandard metadata-led seeds belong to the Rust crawler.
        # Do not broaden the live watch verifier's transport boundary.
        if not target(url):
            continue
        origin = 'https://' + urlsplit(url).hostname
        if origin in attempted:
            continue
        with connect() as db, db.cursor() as cur:
            cur.execute("""SELECT 1 FROM mobster_video_crawl_source
                           WHERE origin=%s AND NOT enabled""", (origin,))
            if cur.fetchone():
                continue
        attempted.add(origin)
        try:
            record, _ = verifier({'url': url})
            if record is not None:
                with connect() as db:
                    indexed += int(persist_public_watch(db, record))
        except Exception as error:
            logging.warning('Open web validation failed=%s', type(error).__name__)
        if len(attempted) >= 2:
            break
    logging.info('Open web snapshot candidates=%d origins=%d indexed=%d',
                 len(urls), len(attempted), indexed)
    return indexed
