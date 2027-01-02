# Oracle-aware performance continuation — 2 January 2027

## Recovery verification baseline

Recovery candidate `64ac003849fdbae1378f13eb8fdbdb7003900dfc`
was verified in isolated CI: 163 Android JVM tests, zero release lint errors,
1,176 backend tests passed (one skipped), browser/session/passkey/authenticator
and synthetic live checks passed; PostgreSQL 18 migration, restricted ACL,
encrypted backup and synthetic restore passed. All 80 paths from the requested
72-hour window were byte-identical at that checkpoint. The candidate includes
required intervening safety and compatibility dependencies; it is not a
byte-identical full December 14 tree. No live Oracle migration or APK was
performed at this checkpoint.

The continuation applies separate, targeted performance changes after that
recovery checkpoint. It must preserve the restored visual design, current
authorization/rights protections and existing APIs. Keep production settings
unchanged until measured infrastructure readiness and release verification.

## P2c. Public topic cache

The public taxonomy `GET /v1/topics` reads a fixed projection of
`content_topic` with three public fields and at most 100 entries. This is
the only eligible server cache key. Valid bearer checks still run before
cache lookup; invalid credentials, other methods, other routes and nonempty
queries do not use this cache. HTTP responses retain `Cache-Control: no-store`.
On misses the original database path executes; data is stored only after
commit. Other feed, search, account, permission, media, upload, signed URL,
credential, job and session data are never cached by this module.

The application cache is disabled by default. When opted in, the fixed local
service is accessed with a four-connection bounded pool, 75ms socket and
connection timeouts, zero retries, and a short circuit-breaker cooldown.
One key, at most 64KiB, signed with a domain-separated server secret; both
a 60-second Valkey TTL and a 60-second signed age limit apply. Bad or oversized
values, invalid signatures and cache outages fall back to the DB. A private
container has a 16MiB cache memory cap, 64MiB container limit, allkeys-LRU,
no persistence or public port, a restricted GET/SET/PING ACL and its own
internal network. The optional overlay provisions nothing outside the host.

### Isolated first, then measured admission on the actual host

Use the existing stock PostgreSQL 18 OCI self-host overlay. Before enabling
the extra overlay on a real host, verify free capacity/limits and an
independently stored encrypted DB backup. Create the private operator secret
directory outside the repo with mode 0700. Generate a new 32-byte random
hex password and corresponding ACL file, e.g.:

```sh
umask 077
mkdir -m 700 /path/to/private-topic-cache
openssl rand -hex 32 > /path/to/private-topic-cache/password
{
  echo 'user default off'
  printf 'user mobster on >%s ~mobster:public:topics:v1 +get +set +ping\n' \
    "$(cat /path/to/private-topic-cache/password)"
} > /path/to/private-topic-cache/acl
chmod 0444 /path/to/private-topic-cache/{password,acl}
```

The parent directory must remain private; the read-only container secret
mounts must be readable by their unprivileged service users. Do not commit,
log or pass the values in command arguments. Set the two exported file paths
`MOBSTER_TOPIC_CACHE_PASSWORD_FILE` and `MOBSTER_TOPIC_CACHE_ACL_FILE`,
then validate with the existing compose overlays plus
`deploy/selfhost/compose.topic-cache.yaml` using `docker compose config --quiet`.
The overlay is optional and does not require actual hosting for source tests.

The source verification workflow runs a loopback-only disposable Valkey
container, tests signed round-trip, ACL denial, Unicode, real expiry and
stopped-container fallback, and tears it down. Unit checks additionally
verify disabled-by-default, no caching of private/oversized values, actual
TTL issuance, validation, and HTTP bearer/method/route compatibility.

Do not infer production speed improvement from the tests. On the actual OCI
host compare repeated-request SQL count, p95 header latency (now includes
`/v1/topics`), cache hit rate, CPU/RAM and timeout/outage impact with the
cache off/on. No meaningful net benefit means omit the optional overlay;
never cache authenticated data or broaden this key without a separate
authorization and freshness audit. To roll back, omit the optional overlay
on the next compatible service deployment; PostgreSQL remains authoritative.

References: [Valkey eviction](https://valkey.io/topics/lru-cache/),
[Valkey Python connections](https://valkey-py.readthedocs.io/en/stable/connections.html),
[official Valkey container](https://hub.docker.com/r/valkey/valkey).
