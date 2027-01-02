#!/usr/bin/env bash
set -euo pipefail
# Disposable network and HTTP fixtures only. No production environment.
test "${GITHUB_ACTIONS:-}" = true
root=$(mktemp -d "${RUNNER_TEMP:?}/mobster-read-scale.XXXXXX")
name="mobster-read-scale-ci-${GITHUB_RUN_ID:?}"
cleanup() {
    docker rm -f "$name-primary" "$name-secondary" "$name-proxy" >/dev/null 2>&1 || true
    docker network rm "$name" >/dev/null 2>&1 || true
    rm -rf -- "$root"
}
trap cleanup EXIT
touch "$root/api.env" "$root/pg-admin" "$root/pg-migrator" "$root/pg-runtime"
mkdir "$root/search"
MOBSTER_API_ENV_FILE="$root/api.env" MOBSTER_SEARCH_DATA_DIR="$root/search" \
MOBSTER_PG_ADMIN_PASSWORD_FILE="$root/pg-admin" MOBSTER_PG_MIGRATOR_PASSWORD_FILE="$root/pg-migrator" \
MOBSTER_PG_RUNTIME_PASSWORD_FILE="$root/pg-runtime" MOBSTER_READ_SCALE_API_IMAGE=mobster-api:fixture \
MOBSTER_READ_SCALE_ADMITTED=true \
docker compose -f deploy/selfhost/compose.yaml -f deploy/selfhost/compose.postgres.yaml \
  -f deploy/selfhost/compose.read-scale.yaml config --format json > "$root/config.json"
python - "$root/config.json" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    services=json.load(f)["services"]
replica=services["api-read-replica"]
assert not replica.get("ports")
assert replica["environment"]["MOBSTER_SEARCH_GATEWAY_ENABLED"]=="false"
assert replica["environment"]["MOBSTER_APPLY_MIGRATIONS"]=="false"
assert replica["environment"]["MOBSTER_DB_POOL_MAX_SIZE"]=="3"
assert services["api-balancer"]["ports"][0]["host_ip"]=="127.0.0.1"
assert services["search"]["network_mode"]=="service:api"
print("Optional read-scale topology verified; primary search is unchanged.")
PY
docker network create --internal "$name" >/dev/null
fixture='import os
from http.server import BaseHTTPRequestHandler,HTTPServer
class H(BaseHTTPRequestHandler):
 def do_GET(self):
  body=os.environ["IDENTITY"].encode()
  self.send_response(200);self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
 def do_POST(self):self.do_GET()
 def log_message(self,*a):pass
HTTPServer(("0.0.0.0",8080),H).serve_forever()'
for role in primary secondary; do
    alias=api
    [[ $role == primary ]] || alias=api-read-replica
    docker run -d --name "$name-$role" --network "$name" --network-alias "$alias" \
        --read-only --user 10001:10001 --cap-drop ALL --security-opt no-new-privileges \
        -e IDENTITY="$role" python:3.12-slim python -c "$fixture" >/dev/null
done
docker run --rm --network "$name" -v "$PWD/deploy/selfhost/read-scale-haproxy.cfg:/usr/local/etc/haproxy/haproxy.cfg:ro" \
  haproxy:3.2.31 haproxy -c -f /usr/local/etc/haproxy/haproxy.cfg >/dev/null
docker run -d --name "$name-proxy" --network "$name" --network-alias proxy-fixture \
  --read-only --cap-drop ALL --security-opt no-new-privileges \
  -v "$PWD/deploy/selfhost/read-scale-haproxy.cfg:/usr/local/etc/haproxy/haproxy.cfg:ro" \
  haproxy:3.2.31 >/dev/null
# Docker internal networks intentionally do not publish host ports. Run a
# disposable client inside the same isolated network instead of opening one.
docker run --rm -i --network "$name" --read-only --user 10001:10001 \
  --cap-drop ALL --security-opt no-new-privileges python:3.12-slim python - <<'PY'
import time, urllib.request
base="http://proxy-fixture:8080"
def request(path,method="GET"):
    req=urllib.request.Request(base+path,method=method,data=b"x" if method=="POST" else None)
    with urllib.request.urlopen(req,timeout=3) as r:return r.read()
seen=set()
for _ in range(40):
    try:
        seen.add(request("/v1/topics"))
        if seen=={b"primary",b"secondary"}:break
    except OSError:pass
    time.sleep(.3)
assert seen=={b"primary",b"secondary"},seen
for _ in range(5):
    assert request("/v1/search")==b"primary"
    assert request("/v1/me/profile","POST")==b"primary"
    assert request("/v1/media/private-example")==b"primary"
print("Real HAProxy distributed allowlisted GETs; search, writes and media stayed primary.")
PY
docker stop "$name-secondary" >/dev/null
docker run --rm -i --network "$name" --read-only --user 10001:10001 \
  --cap-drop ALL --security-opt no-new-privileges python:3.12-slim python - <<'PY'
import time,urllib.request
url="http://proxy-fixture:8080/v1/topics"
for _ in range(36):
    try:
        responses=[]
        for _ in range(6):
            with urllib.request.urlopen(url,timeout=3) as r:responses.append(r.read())
        if responses==[b"primary"]*6:
            print("Real HAProxy failed over selected reads to the healthy primary.")
            break
    except OSError:pass
    time.sleep(.4)
else:raise AssertionError("replica failure did not recover via primary")
PY
