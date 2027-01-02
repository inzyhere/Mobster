#!/usr/bin/env bash
# Operator-owned local preflight only. Never starts a service or spends money.
set -euo pipefail
fail(){ echo "Read-scale preflight: $1" >&2; exit 1; }
[[ $# == 1 && $1 =~ ^[a-z0-9][a-z0-9_-]{0,39}$ ]] || fail "expected existing Compose project"
[[ ${MOBSTER_READ_SCALE_ADMITTED:-} == true ]] || fail "measured capacity and compatibility admission required"
[[ -n ${MOBSTER_READ_SCALE_API_IMAGE:-} ]] || fail "locally verified API image required"
[[ $(nproc) -ge 2 ]] || fail "insufficient host CPU count"
available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
[[ $available =~ ^[0-9]+$ ]] && (( available >= 1572864 )) || fail "insufficient available memory headroom"
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
compose=(docker --host unix:///var/run/docker.sock compose --project-directory "$root" -p "$1" \
    -f "$root/deploy/selfhost/compose.yaml" -f "$root/deploy/selfhost/compose.postgres.yaml")
api=$("${compose[@]}" ps -q api)
[[ $api =~ ^[0-9a-f]{12,64}$ ]] || fail "expected one current API service"
active=$(docker --host unix:///var/run/docker.sock inspect --format '{{.Image}}' "$api")
candidate=$(docker --host unix:///var/run/docker.sock image inspect --format '{{.Id}}' "$MOBSTER_READ_SCALE_API_IMAGE")
[[ $active =~ ^sha256:[0-9a-f]{64}$ && $active == "$candidate" ]] || fail "replica image must be identical to active primary"
docker --host unix:///var/run/docker.sock exec "$api" python -m mobster.portable_db check-api >/dev/null
echo "Read-scale local prerequisites passed; verify actual readiness and measured traffic before changing ingress."
