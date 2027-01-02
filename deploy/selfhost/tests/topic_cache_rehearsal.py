"""Real loopback-only Valkey smoke test for disposable CI; no live credentials."""
import os
import sys
from pathlib import Path

from valkey import Valkey
from valkey.exceptions import NoPermissionError
from valkey.backoff import NoBackoff
from valkey.retry import Retry

from backend.mobster.public_topic_cache import KEY, PublicTopicCache


def main():
    if os.environ.get("MOBSTER_TOPIC_CACHE_REHEARSAL") != "synthetic-ci-only":
        raise RuntimeError("requires explicit synthetic fixture marker")
    port = int(os.environ["MOBSTER_TOPIC_CACHE_TEST_PORT"])
    assert 1024 <= port <= 65535
    password = Path(os.environ["MOBSTER_TOPIC_CACHE_TEST_PASSWORD"]).read_text().strip()
    client = Valkey(host="127.0.0.1", port=port, username="mobster", password=password,
                    socket_connect_timeout=0.2, socket_timeout=0.2, retry=Retry(NoBackoff(), 0),
                    retry_on_timeout=False, max_connections=4, decode_responses=False,
                    lib_name=None, lib_version=None)
    cache = PublicTopicCache(client, b"fixture-only-topic-secret-32bytes!")
    if sys.argv[1:] == ["outage"]:
        assert cache.read() is None
        assert cache.counters()["unavailable"] == 1
        print("Stopped disposable cache falls back safely.")
        return
    assert not sys.argv[1:]
    assert client.ping()
    assert cache.read() is None
    result = {"items": [{"topicId": "11111111-1111-4111-8111-111111111111",
                         "label": "गेमिंग", "canonicalKeyword": "gaming"}]}
    cache.write(result)
    assert cache.read() == result
    for forbidden in (lambda: client.set("other:key", "must-deny"), lambda: client.keys("*")):
        try:
            forbidden()
        except NoPermissionError:
            pass
        else:
            raise AssertionError("topic cache ACL admitted a forbidden operation")
    wrong = PublicTopicCache(client, b"another-fixture-secret-32bytes!")
    assert wrong.read() is None
    # Same key, short disposable TTL: verify real server expiry without sleeping 60s.
    client.set(KEY, b"invalid", ex=1)
    assert cache.read() is None
    import time
    time.sleep(1.2)
    assert client.get(KEY) is None
    print("Real Valkey round-trip, restricted ACL, signature, Unicode and expiry passed.")


if __name__ == "__main__":
    main()
