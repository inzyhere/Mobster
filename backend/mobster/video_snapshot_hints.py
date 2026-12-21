"""Bounded independent URL discovery from Common Crawl WAT metadata.

A snapshot is a source of candidate URLs, not current video or safety evidence.
Reuse the existing origin transport, verifier, and canonical PostgreSQL index.
No full archive download, raw query forwarding, playback grant, or provider
specific host allowlist. Uses the existing robots-aware crawl policy.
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
from urllib.error import HTTPError, URLError
from socket import gaierror

from .video_discovery_providers import _client
from .video_discovery_urls import (PLAYER_META_KEYS, canonical_public_embed_watch,
                                   declared_player_watch, discovery_hint_url, discovery_link_url,
                                   metadata_only_origin, watch_target as target)
from .video_search import public_url, document_page, video_navigation_url

CATALOGUE = 'https://index.commoncrawl.org/collinfo.json'
DATA = 'https://data.commoncrawl.org/'
MAX_MANIFEST = 4 * 1024 * 1024
MAX_SAMPLE = 2 * 1024 * 1024
MAX_EXPANDED = 16 * 1024 * 1024


def html_candidate(url):
    """Only the HTML lifecycle uses this narrower subset of WAT hints.

    The online worker can independently verify metadata-only URLs via the
    official endpoint. Those URLs must never enter the HTML checkpoint.
    """
    return target(url, metadata_evidence=True) and not metadata_only_origin(url)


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
    if not target(page, metadata_evidence=True):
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
            'video', 'video.movie', 'video.episode', 'video.tv_show', 'video.other'):
        return False
    # Require corroborating video and thumbnail metadata, but do not
    # resolve or fetch the advertised media or image URLs.
    players = tags.get('og:video', set()) | tags.get('og:video:url', set()) | tags.get('og:video:secure_url', set())
    images = tags.get('og:image', set()) | tags.get('og:image:url', set()) | tags.get('og:image:secure_url', set())
    return any(public_url(x) for x in players) and any(public_url(x) for x in images)


def remember_hint(hosts, url, strong):
    """Bound per-origin hints; archived video evidence can replace weak hints."""
    host = urlsplit(url).hostname
    if host not in hosts and len(hosts) >= 128:
        return
    bucket = hosts.setdefault(host, {})
    if url in bucket:
        bucket[url] = bucket[url] or strong
    elif len(bucket) < 4:
        bucket[url] = strong
    elif strong:
        weak = next((u for u, evidence in reversed(tuple(bucket.items())) if not evidence), None)
        if weak is not None:
            del bucket[weak]
            bucket[url] = True


def select_hints(hosts, limit):
    """Prefer evidence across origins, then fair URL-shaped fallback."""
    selected = []
    for strong in (True, False):
        groups = [tuple(u for u, evidence in bucket.items() if evidence == strong)
                  for bucket in hosts.values()]
        for offset in range(4):
            for group in groups:
                if offset < len(group):
                    selected.append((group[offset], strong))
                    if len(selected) == limit:
                        return selected
    return selected


def _label(url, head=None, anchor=None):
    """Prefer publisher metadata, then page titles, anchors and finally URL slugs."""
    from .video_search import tokens
    if isinstance(head, dict):
        for meta in (head.get('Metas') or [])[:256] if isinstance(head.get('Metas'), list) else ():
            if isinstance(meta, dict) and str(meta.get('property') or meta.get('name')).lower() == 'og:title':
                value = meta.get('content')
                if isinstance(value, str) and tokens(value[:300]):
                    return 3, value[:300]
        value = head.get('Title')
        if isinstance(value, str) and tokens(value[:300]):
            return 2, value[:300]
    if isinstance(anchor, str) and tokens(anchor[:300]):
        return 1, anchor[:300]
    # No host, query-string or user identifiers: only the observed public
    # path's slug may provide a weak routing hint.
    return 0, re.sub(r'[/_.~-]+', ' ', urlsplit(url).path)[:300]


def hint_title(url, head=None, anchor=None):
    """Return bounded public discovery text, not verified video metadata."""
    return _label(url, head, anchor)[1]


def _keep_label(labels, url, candidate):
    if url not in labels or candidate[0] > labels[url][0]:
        labels[url] = candidate


def _collect_hints(raw, limit, labels):
    """Preserve archived video evidence separately from weak URL-shape hints."""
    if type(limit) is not int or not 1 <= limit <= 128:
        raise ValueError('invalid candidate budget')
    hosts = {}
    consumed = 0
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        while consumed < MAX_EXPANDED:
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
                # An explicit non-video page type is contrary evidence for
                # a self-URL hint, even when its path contains /videos/.
                # Ordinary outbound links remain discovery hints.
                head = html.get('Head')
                metas = head.get('Metas', []) if isinstance(head, dict) else []
                kinds = set()
                directives = set()
                players = []
                # A truncated head could hide a later opt-out or conflicting
                # declaration. Skip this record, preserving its siblings.
                if not isinstance(metas, list) or len(metas) > 256:
                    continue
                for meta in metas:
                    if not isinstance(meta, dict):
                        continue
                    key = meta.get('property') or meta.get('name')
                    value = meta.get('content')
                    if not isinstance(key, str) or not isinstance(value, str):
                        continue
                    key = key.strip().lower()
                    if key in PLAYER_META_KEYS:
                        players.append(value)
                    if key == 'og:type':
                        kinds.add(value.strip().lower())
                    if key in ('robots', 'mobsterbot', 'mobstervideobot'):
                        directives.update(re.findall(r'[a-z]+', value.lower()))
                opted_out = bool(directives & {'noindex','none','noarchive','nosnippet','noimageindex','nofollow'})
                canonical = discovery_hint_url(page)
                strong = metadata_video_hint(canonical, html)
                if not opted_out and (strong or (not kinds and target(canonical))):
                    remember_hint(hosts, canonical, strong)
                    if labels is not None and canonical in hosts.get(urlsplit(canonical).hostname, {}):
                        _keep_label(labels, canonical, _label(canonical, head))
                if directives & {'nofollow','none'}:
                    continue
                if players and not opted_out:
                    watch = declared_player_watch(players)
                    if watch and watch != canonical and target(watch):
                        remember_hint(hosts, watch, False)
                        if labels is not None and watch in hosts.get(urlsplit(watch).hostname, {}):
                            _keep_label(labels, watch, _label(watch))
                links = html.get('Links', [])
                if isinstance(links, list):
                    # WAT includes images and scripts in Links. Bound both
                    # the raw scan and the number of URLs we actually parse.
                    remaining = 100
                    for link in links[:512]:
                        if remaining == 0:
                            break
                        if (not isinstance(link, dict) or link.get('path') not in ('A@/href','IFRAME@/src')
                                or not isinstance(link.get('url'), str) or len(link['url']) > 2048
                                or 'nofollow' in str(link.get('rel', '')).lower()):
                            continue
                        remaining -= 1
                        try:
                            value = urljoin(page, link['url'])
                        except ValueError:
                            # A malformed link must not discard its siblings.
                            continue
                        embedded = link['path'] == 'IFRAME@/src'
                        if embedded:
                            if opted_out:
                                continue
                            # Only extract an explicit public watch identity.
                            # Never enqueue the iframe or treat it as proof.
                            url = canonical_public_embed_watch(value)
                        else:
                            url = discovery_hint_url(value) if opted_out else discovery_link_url(value)
                        if url != canonical and target(url, metadata_evidence=embedded):
                            remember_hint(hosts, url, False)
                            if labels is not None and url in hosts.get(urlsplit(url).hostname, {}):
                                anchor = None if opted_out or embedded else link.get('text')
                                _keep_label(labels, url, _label(url, anchor=anchor))
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
    return select_hints(hosts, limit)


def extract_hints(raw, *, limit=32, titles=None):
    labels = {} if titles is not None else None
    selected = _collect_hints(raw, limit, labels)
    if titles is not None:
        titles.update((url, labels[url][1]) for url, _ in selected if url in labels)
    return selected


def extract_urls(raw, *, limit=32):
    return tuple(url for url, _ in extract_hints(raw, limit=limit))


def snapshot_candidates(*, reader=read_prefix, now=None, samples=1, titles=None):
    """Acquire bounded seed hints across distinct WAT files, without DB writes."""
    paths = choose_wat_paths(reader=reader, now=now, samples=samples)
    hosts = {}
    labels = {} if titles is not None else None
    failures = 0
    for path in paths:
        try:
            sample_labels = {} if titles is not None else None
            hints = _collect_hints(reader(DATA + path, MAX_SAMPLE),
                                   128 if samples > 1 else 32, sample_labels)
        except HTTPError as exc:
            # Every sample shares the archive host. A throttle or explicit
            # Retry-After is a source-level pause, not a reason to try another file.
            if exc.code in (429, 503) or (exc.headers or {}).get('Retry-After'):
                raise
            exc.close()
            failures += 1
            continue
        except URLError as exc:
            if isinstance(exc.reason, gaierror):
                raise
            failures += 1
            continue
        except gaierror:
            raise
        except (OSError, ValueError, EOFError):
            failures += 1
            continue
        for url, strong in hints:
            remember_hint(hosts, url, strong)
            if sample_labels and url in sample_labels and url in hosts.get(urlsplit(url).hostname, {}):
                _keep_label(labels, url, sample_labels[url])
    if paths and failures == len(paths):
        raise OSError('all WAT samples unavailable')
    selected = select_hints(hosts, 32 if samples == 1 else 128)
    if titles is not None:
        titles.update((url, labels[url][1]) for url, _ in selected if url in labels)
    logging.info('WAT samples=%d failed=%d evidence_hints=%d shape_hints=%d',
                 len(paths), failures, sum(strong for _, strong in selected),
                 sum(not strong for _, strong in selected))
    return tuple(url for url, _ in selected)
