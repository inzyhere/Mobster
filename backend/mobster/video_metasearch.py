"""Run the pinned standalone SearXNG Videos CLI without application credentials."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
from urllib.parse import urlsplit
import uuid

from .video_search import row
from .video_watch import target

_CLI = Path(__file__).resolve().parents[2] / 'search-engine' / 'searxng_videos.py'
_SLOT = threading.BoundedSemaphore(1)


def installed():
    return _CLI.is_file() and (_CLI.parent / 'searxng/searx/search/__init__.py').is_file()


def parse_leads(payload):
    if len(payload) > 65536:
        raise ValueError('oversized video leads')
    items = json.loads(payload)
    if not isinstance(items, list) or len(items) > 20:
        raise ValueError('invalid video leads')
    unique = {}
    for item in items:
        if not isinstance(item, list) or len(item) != 3:
            continue
        engine, url, title = item
        hit = row(title, url, provider='candidate')
        if not hit or url != hit['url'] or not target(url):
            continue
        parsed = urlsplit(url)
        if parsed.query or parsed.fragment or parsed.netloc != parsed.hostname:
            continue
        if engine == 'dailymotion' and parsed.hostname == 'www.dailymotion.com':
            if not re.fullmatch(r'/video/x[a-z0-9]{5,15}', parsed.path):
                continue
        elif engine == 'sepiasearch' and parsed.path.startswith('/videos/watch/'):
            try:
                uid = str(uuid.UUID(parsed.path.split('/')[-1]))
            except ValueError:
                continue
            if parsed.path != '/videos/watch/' + uid:
                continue
            hit['provider_video_uuid'] = uid
        else:
            continue
        unique.setdefault(url, hit)
    return list(unique.values())


def videos(phrase):
    from .video_discovery_providers import lookup_phrase
    word = lookup_phrase(phrase)
    if not word:
        return []
    if not _SLOT.acquire(blocking=False):
        raise TimeoutError('metasearch busy')
    try:
        env = {'PATH': os.defpath}
        for key in ('HTTPS_PROXY', 'SSL_CERT_FILE'):
            if os.getenv(key):
                env[key] = os.environ[key]
        result = subprocess.run(
            [sys.executable, '-I', '-B', str(_CLI)], input=word.encode('utf-8'),
            env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=11, check=True)
        return parse_leads(result.stdout)
    finally:
        _SLOT.release()
