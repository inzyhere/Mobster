#!/usr/bin/env bash
# Verify newest completed encrypted bundle without opening the private identity.
# No deletion, data migration, or automatic upload.
set -euo pipefail
fail() { printf 'PostgreSQL backup health: %s\n' "$1" >&2; exit 1; }
[[ $# == 2 ]] || fail "usage: backup-health.sh MOUNT_DIRECTORY MAX_AGE_HOURS"
destination=$1
max_hours=$2
[[ $max_hours =~ ^[1-9][0-9]{0,2}$ ]] && (( max_hours <= 168 )) || fail "invalid recovery-point window"
[[ $destination = /* && -d $destination && ! -L $destination ]] || fail "expected existing absolute mount"
destination=$(realpath -e -- "$destination")
[[ $destination != / ]] && mountpoint -q "$destination" || fail "backup destination is not mounted"
[[ $(stat -c '%u:%a' "$destination") == "$(id -u):700" ]] || fail "invalid private backup directory"
exec 9<"$destination"
flock -sn 9 || fail "backup running; health check deferred"
cd /proc/self/fd/9
mountpoint -q . || fail "backup mount changed"
shopt -s nullglob
export LC_ALL=C
latest=""
for path in mobster-*; do
    [[ -d $path && ! -L $path && $path =~ ^mobster-[0-9]{8}T[0-9]{6}Z-[a-zA-Z0-9]{10}$ ]] || continue
    [[ -z $latest || $path > $latest ]] && latest=$path
done
[[ -n $latest ]] || fail "no completed encrypted bundle"
[[ -f $latest/database.pgdump.age && ! -L $latest/database.pgdump.age && -s $latest/database.pgdump.age ]] || fail "archive missing"
[[ -f $latest/SHA256SUMS && ! -L $latest/SHA256SUMS ]] || fail "checksum missing"
# Refuse additional files/key paths from a manifest. Only the exact encrypted
# archive may be read by the checksum checker.
[[ $(wc -l < "$latest/SHA256SUMS") -eq 1 && $(wc -c < "$latest/SHA256SUMS") -eq 86 ]] || fail "invalid checksum manifest"
grep -Eq '^[a-f0-9]{64}  database\.pgdump\.age$' "$latest/SHA256SUMS" || fail "invalid checksum entry"
now=$(date +%s)
mtime=$(stat -c %Y "$latest/database.pgdump.age")
(( mtime <= now && now - mtime <= max_hours * 3600 )) || fail "last encrypted bundle is outside recovery-point target"
read -r expected filename < "$latest/SHA256SUMS"
actual=$(sha256sum -- "$latest/database.pgdump.age")
[[ $filename == database.pgdump.age && ${actual%% *} == "$expected" ]] || fail "encrypted archive checksum mismatch"
printf 'Latest encrypted backup checksum and freshness passed: %s\n' "$latest"
