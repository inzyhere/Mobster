"""Run the pinned standalone SearXNG Videos CLI without application credentials."""
import json
import logging
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
import uuid

from .video_search import row
from .video_watch import target

_CLI = Path(__file__).resolve().parents[2] / 'search-engine' / 'searxng_videos.py'
_SLOT = threading.BoundedSemaphore(1)
# Includes starting Python and loading the engine on a shared CPU. The
# upstream request limit is still 8s and this is off the HTTP request path.
PROCESS_SECONDS = 60
_child = None


class Busy(Exception):
    """Local saturation is not a provider failure."""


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


def _close():
    global _child
    process, _child = _child, None
    if process is not None:
        if process.poll() is None:
            process.kill()
        process.wait()
        process.stdin.close()
        process.stdout.close()


def close():
    with _SLOT:
        _close()


def _process():
    global _child
    if _child is None or _child.poll() is not None:
        _close()
        env = {'PATH': os.defpath}
        for key in ('HTTPS_PROXY', 'SSL_CERT_FILE'):
            if os.getenv(key):
                env[key] = os.environ[key]
        # No socket or server. EOF closes the child if the Gunicorn worker exits.
        _child = subprocess.Popen(
            [sys.executable, '-I', str(_CLI)], cwd=os.path.abspath(os.sep),
            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, bufsize=0)
    return _child


def warm():
    """Begin imports after fork without sending input or waiting for startup."""
    if not _SLOT.acquire(blocking=False):
        return
    try:
        _process()
    except OSError as exc:
        logging.warning('Video metasearch start failed=%s', type(exc).__name__)
    finally:
        _SLOT.release()


def _reply(stream, deadline):
    # A partial line must not keep a lookup alive past its deadline.
    payload = bytearray()
    while len(payload) <= 65536:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([stream], [], [], remaining)[0]:
            raise TimeoutError('metasearch deadline')
        block = os.read(stream.fileno(), 65537 - len(payload))
        if not block:
            raise EOFError('metasearch stopped')
        payload.extend(block)
        if b'\n' in block:
            if payload.count(b'\n') != 1 or payload[-1:] != b'\n':
                raise ValueError('invalid metasearch response')
            return bytes(payload[:-1])
    raise ValueError('oversized metasearch response')


def videos(phrase):
    from .video_discovery_providers import lookup_phrase
    word = lookup_phrase(phrase)
    if not word:
        return []
    if not _SLOT.acquire(blocking=False):
        raise Busy()
    try:
        started = time.monotonic()
        try:
            process = _process()
            # One outstanding request, smaller than the atomic pipe write limit.
            message = word.encode('utf-8') + b'\n'
            if process.stdin.write(message) != len(message):
                raise OSError('incomplete metasearch request')
            payload = _reply(process.stdout, started + PROCESS_SECONDS)
        except Exception:
            # Discard the pipe so a late response cannot reach the next caller.
            _close()
            raise
        if payload == b'null':
            raise RuntimeError('metasearch unavailable')
        hits = parse_leads(payload)
        logging.info('Video metasearch seconds=%.2f leads=%d', time.monotonic() - started, len(hits))
        return hits
    finally:
        _SLOT.release()
