"""Optional, integrity-checked cache of the public taxonomy, never identity data."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import time
import uuid

from .dependency_circuit import DependencyCircuit

KEY = "mobster:public:topics:v1"
TTL_SECONDS = 60
MAX_BYTES = 64 * 1024
SECRET_FILE = "/run/secrets/mobster_topic_cache_password"


def _valid_topics(result):
    if not isinstance(result, dict) or set(result) != {"items"}:
        return False
    items = result["items"]
    if not isinstance(items, list) or len(items) > 100:
        return False
    seen = set()
    for row in items:
        if not isinstance(row, dict) or set(row) != {"topicId", "label", "canonicalKeyword"}:
            return False
        topic = row["topicId"]
        if not isinstance(topic, str) or topic in seen:
            return False
        try:
            if str(uuid.UUID(topic)) != topic:
                return False
        except ValueError:
            return False
        seen.add(topic)
        if any(not isinstance(row[k], str) or not 1 <= len(row[k]) <= 512
               for k in ("label", "canonicalKeyword")):
            return False
    return True


class PublicTopicCache:
    """One capped key; signed data and age check protect against cache poisoning.

    Cache misses, invalid responses and unavailable connections never replace the
    authoritative SQL query. No query, account ID, credential or URL is cached.
    """

    def __init__(self, client, cursor_secret, *, clock=time.time, circuit=None):
        self.client = client
        self.clock = clock
        self.key = hmac.digest(bytes(cursor_secret), b"mobster-public-topic-cache-v1", "sha256")
        self.circuit = circuit or DependencyCircuit(threshold=1, cooldown=15, max_inflight=4)
        self._lock = threading.Lock()
        self._counts = {key: 0 for key in ("hit", "miss", "rejected", "unavailable", "write")}
        self._window = dict(self._counts)
        self._since = time.monotonic()

    def _count(self, key):
        report = None
        with self._lock:
            self._counts[key] += 1
            self._window[key] += 1
            now = time.monotonic()
            if now - self._since >= 60:
                report = self._window
                self._window = dict.fromkeys(self._counts, 0)
                self._since = now
        if report is not None:
            try:
                logging.getLogger("gunicorn.error").info(
                    "mobster_public_topic_cache %s", json.dumps(report, separators=(",", ":")))
            except Exception:
                # Metrics cannot change a successful response.
                pass

    def counters(self):
        with self._lock:
            return dict(self._counts)

    def read(self):
        try:
            raw = self.circuit.call(lambda: self.client.get(KEY), failure=Exception)
        except Exception:
            self._count("unavailable")
            return None
        if raw is None:
            self._count("miss")
            return None
        try:
            if not isinstance(raw, bytes) or not 33 < len(raw) <= MAX_BYTES:
                raise ValueError("invalid value length")
            signature, body = raw[:32], raw[32:]
            if not hmac.compare_digest(signature, hmac.digest(self.key, body, "sha256")):
                raise ValueError("invalid value signature")
            envelope = json.loads(body.decode("utf-8"))
            if (not isinstance(envelope, dict) or set(envelope) != {"issued", "data"}
                    or type(envelope["issued"]) is not int
                    or not 0 <= int(self.clock()) - envelope["issued"] < TTL_SECONDS
                    or not _valid_topics(envelope["data"])):
                raise ValueError("invalid or expired value")
        except (ValueError, TypeError, UnicodeError, OverflowError):
            self._count("rejected")
            return None
        self._count("hit")
        return envelope["data"]

    def write(self, result):
        if not _valid_topics(result):
            self._count("rejected")
            return
        try:
            body = json.dumps({"issued": int(self.clock()), "data": result}, ensure_ascii=False,
                              separators=(",", ":")).encode("utf-8")
            if len(body) + 32 > MAX_BYTES:
                self._count("rejected")
                return
            raw = hmac.digest(self.key, body, "sha256") + body
            self.circuit.call(lambda: self.client.set(KEY, raw, ex=TTL_SECONDS), failure=Exception)
            self._count("write")
        except Exception:
            self._count("unavailable")


def configured_public_topic_cache(environ, cursor_secret):
    """The optional compose overlay has one fixed internal destination.

    No configurable remote Redis URL, no public port, no login/session caching.
    A malformed or absent secret simply leaves the existing database path alone.
    """
    if environ.get("MOBSTER_PUBLIC_TOPIC_CACHE_ENABLED", "").strip().lower() != "true":
        return None
    try:
        from valkey import Valkey
        from valkey.backoff import NoBackoff
        from valkey.retry import Retry
        with open(SECRET_FILE, "rb") as stream:
            password = stream.read(130).strip().decode("ascii")
        if len(password) != 64 or any(ch not in "0123456789abcdef" for ch in password):
            raise ValueError("invalid local cache password")
        client = Valkey(host="public-topic-cache", port=6379, username="mobster",
                        password=password, socket_connect_timeout=0.075,
                        socket_timeout=0.075, retry=Retry(NoBackoff(), 0),
                        retry_on_timeout=False, health_check_interval=0,
                        max_connections=4, decode_responses=False,
                        lib_name=None, lib_version=None)
        return PublicTopicCache(client, cursor_secret)
    except Exception:
        logging.getLogger(__name__).warning("Optional public topic cache disabled: local setup unavailable")
        return None
