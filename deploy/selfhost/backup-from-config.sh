#!/usr/bin/env bash
# Host timer adapter; intentionally refuses to run until the operator has
# verified an independent destination and a real decrypt/restore rehearsal.
set -euo pipefail
[[ ${MOBSTER_BACKUP_INDEPENDENT_MOUNT_VERIFIED:-} == true &&
   ${MOBSTER_BACKUP_RESTORE_VERIFIED:-} == true ]] || {
    echo 'Backup scheduling is not admitted: independent mount and restore evidence required.' >&2
    exit 1
}
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
exec bash "$root/backup-postgres.sh" "${MOBSTER_BACKUP_COMPOSE_PROJECT:?}" \
    /mnt/mobster-backup "${MOBSTER_BACKUP_AGE_PUBLIC_RECIPIENT:?}"
