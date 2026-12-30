#!/usr/bin/env bash
# Invoked explicitly by the host administrator or a restricted host timer.
# Never enable a timer until the destination and recovery key are verified.
set -euo pipefail
umask 077
fail() { printf 'PostgreSQL backup: %s\n' "$1" >&2; exit 1; }
[[ $# == 3 ]] || fail "usage: backup-postgres.sh COMPOSE_PROJECT MOUNT_DIRECTORY AGE_PUBLIC_RECIPIENT"
project=$1
destination=$2
recipient=$3
[[ $project =~ ^[a-z0-9][a-z0-9_-]*$ ]] || fail "invalid Compose project"
[[ $recipient =~ ^age1[0-9a-z]{58}$ ]] || fail "expected a native age public recipient"
[[ $destination = /* && -d $destination && ! -L $destination ]] || fail "expected an existing absolute mount directory"
destination=$(realpath -e -- "$destination")
[[ $destination != / ]] || fail "refusing root filesystem"
# Prevent silently continuing on the local disk if the backup mount drops.
mountpoint -q -- "$destination" || fail "backup destination is not mounted"
[[ $(stat -c '%u:%a' -- "$destination") == "$(id -u):700" ]] || fail "destination must be owned by the backup operator with mode 700"
for tool in docker age flock timeout sha256sum sync; do
    command -v "$tool" >/dev/null || fail "required backup tool is missing"
done
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
# Directory FD pins the mount while working and avoids following a lock symlink.
exec 9<"$destination"
flock -n 9 || fail "another backup is running"
cd -- /proc/self/fd/9
mountpoint -q . || fail "backup mount changed before opening"
[[ $(stat -c '%u:%a' .) == "$(id -u):700" ]] || fail "backup mount permissions changed"
staging=$(mktemp -d .mobster-backup.XXXXXXXXXX)
trap 'rm -rf -- "$staging"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# Resolve compose paths before changing directory; never let an inherited PGHOST
# target another server. The database superuser is only used inside its container
# so the dump includes FORCE RLS data. No plaintext dump exists on host storage.
compose=(docker --host unix:///var/run/docker.sock compose --project-directory "$root" -p "$project" -f "$root/deploy/selfhost/compose.yaml" -f "$root/deploy/selfhost/compose.postgres.yaml")
if ! timeout --kill-after=10s 45m "${compose[@]}" exec -T postgres pg_dump \
    -h /var/run/postgresql -p 5432 -U postgres -d mobster --no-password \
    --format=custom --no-owner --no-privileges --lock-wait-timeout=10s |
    timeout --kill-after=10s 45m age --encrypt --recipient "$recipient" > "$staging/database.pgdump.age"; then
    fail "dump or encryption failed; no completed backup published"
fi
[[ -s $staging/database.pgdump.age ]] || fail "empty encrypted archive"
(cd "$staging" && sha256sum database.pgdump.age > SHA256SUMS)
sync -f "$staging"
name="mobster-$(date -u +%Y%m%dT%H%M%SZ)-${staging##*.}"
# Same-filesystem rename publishes archive and checksum together; never overwrite.
mv -T -n -- "$staging" "$name"
[[ ! -e $staging ]] || fail "backup target already exists"
sync -f .
printf 'Completed encrypted backup: %s\n' "$name"
