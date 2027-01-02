#!/usr/bin/env bash
set -euo pipefail
# Disposable CI only, never deploy to a remote host.
test "${GITHUB_ACTIONS:-}" = true
root=$(mktemp -d "${RUNNER_TEMP:?}/mobster-topic-cache.XXXXXX")
chmod 700 "$root"
name="mobster-topic-cache-ci-${GITHUB_RUN_ID:?}"
cleanup() { docker rm -f "$name" >/dev/null 2>&1 || true; rm -rf -- "$root"; }
trap cleanup EXIT
umask 077
openssl rand -hex 32 > "$root/password"
{
  echo 'user default off'
  printf 'user mobster on >%s ~mobster:public:topics:v1 +get +set +ping\n' "$(cat "$root/password")"
} > "$root/acl"
# The containing directory is private; the unprivileged container must read its mount.
chmod 0444 "$root/acl"
# Validate the same optional deployment overlay without starting DB/API services.
touch "$root/api.env" "$root/pg-admin" "$root/pg-migrator" "$root/pg-runtime"
mkdir "$root/search"
MOBSTER_API_ENV_FILE="$root/api.env" MOBSTER_SEARCH_DATA_DIR="$root/search" \
MOBSTER_PG_ADMIN_PASSWORD_FILE="$root/pg-admin" MOBSTER_PG_MIGRATOR_PASSWORD_FILE="$root/pg-migrator" \
MOBSTER_PG_RUNTIME_PASSWORD_FILE="$root/pg-runtime" MOBSTER_TOPIC_CACHE_PASSWORD_FILE="$root/password" \
MOBSTER_TOPIC_CACHE_ACL_FILE="$root/acl" \
docker compose -f deploy/selfhost/compose.yaml -f deploy/selfhost/compose.postgres.yaml \
  -f deploy/selfhost/compose.topic-cache.yaml config --format json > "$root/compose.json"
python - "$root/compose.json" <<'PYCONFIG'
import json, sys
with open(sys.argv[1]) as stream:
    config = json.load(stream)
cache = config["services"]["public-topic-cache"]
api = config["services"]["api"]
assert not cache.get("ports")
assert set(cache["networks"]) == {"topic_cache_private"}
assert config["networks"]["topic_cache_private"]["internal"] is True
assert "topic_cache_private" in api["networks"]
assert api["environment"]["MOBSTER_PUBLIC_TOPIC_CACHE_ENABLED"] == "true"
print("Optional cache overlay is private and validated.")
PYCONFIG
docker run -d --name "$name" --user 999:999 --read-only --cap-drop ALL \
  --security-opt no-new-privileges --memory 64m --pids-limit 64 \
  --tmpfs /data:rw,noexec,nosuid,size=16m \
  -p 127.0.0.1::6379 -v "$root/acl:/run/secrets/mobster_topic_cache_acl:ro" \
  valkey/valkey:8.1.13 valkey-server --bind 0.0.0.0 --protected-mode yes \
  --aclfile /run/secrets/mobster_topic_cache_acl --maxmemory 16mb \
  --maxmemory-policy allkeys-lru --save "" --appendonly no --dir /data >/dev/null
export MOBSTER_TOPIC_CACHE_TEST_PORT
MOBSTER_TOPIC_CACHE_TEST_PORT=$(docker port "$name" 6379/tcp | sed -n 's/^127\.0\.0\.1://p')
export MOBSTER_TOPIC_CACHE_TEST_PASSWORD="$root/password"
export MOBSTER_TOPIC_CACHE_REHEARSAL=synthetic-ci-only
export PYTHONPATH="$PWD:$PWD/backend"
# Wait for the local socket, without printing the generated password.
python - <<'PY'
import os, socket, time
for _ in range(40):
    try:
        with socket.create_connection(("127.0.0.1", int(os.environ["MOBSTER_TOPIC_CACHE_TEST_PORT"])), timeout=.2):
            break
    except OSError:
        time.sleep(.25)
else:
    raise SystemExit("disposable Valkey did not become ready")
PY
python deploy/selfhost/tests/topic_cache_rehearsal.py
docker stop "$name" >/dev/null
python deploy/selfhost/tests/topic_cache_rehearsal.py outage
