# Provider-independent PostgreSQL 18 host

## Decision

The Gemini research and independent audit agree: self-host PostgreSQL on an
authorized free/sponsored VM instead of moving between managed monthly quotas.
First target: OCI Always Free A1 (2 OCPU, 12 GB RAM, 200 GB combined boot/block
storage, 10 TB outbound per month; capacity, identity and idle-reclamation
limits). No SLA or literally infinite infrastructure. Do not upgrade to
PAYG. If unavailable, use the same stack only on a sponsor-approved VM.
[OCI limits](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm).
Aiven's free 20-connection/1 GB storage plan is a limited bridge, not a
guaranteed unlimited production solution.

The actual canonical migration tree through 121 needs PostgreSQL compatibility,
UTF8, ICU ("und-x-icu") and pg_trgm. pgvector is optional; the packaged image
makes it available without activating optional schemas. Reuse the existing
API, search containers and opt-in upload worker. No new database engine,
Android API change, separate identity, or external pooler. SQL and direct
LISTEN/NOTIFY traffic remain on the private same-host Docker network.

Production is untouched. The Neon project has exhausted its 5 GB allowance;
no actual data export/migration before sufficient headroom is confirmed.
R2 is NOT guaranteed ₹0: egress is free but storage and operations are billed
above allowances ([pricing](https://developers.cloudflare.com/r2/pricing/)).
Do not subscribe or migrate objects without explicit zero-bill protection
and approved storage terms. Preserve current S3 object keys, provider
references, pending upload grants, privacy policy and deletion semantics.
Physical VM capacity does not solve the separate scalable media-storage problem.

## Isolated target preparation

Use a persistent authorized Linux VM with Docker Compose v2. Verify the exact
upstream PostgreSQL 18/pgvector image digest and architecture before actual
deployment, set MOBSTER_POSTGRES_IMAGE to the reviewed immutable digest.
The major tag is useful for rehearsal. Apply patches deliberately after
restore tests. PostgreSQL 18 mounts the volume at /var/lib/postgresql (not
the older /data path). Protect the filesystem, restrict SSH to authorized
administrators, expose only TLS API ingress and never public 5432/8787.
Keep the existing API hostname/passkey RP and validated proxy configuration.

Create three distinct random credentials in private mode-600 files outside
the repository. Set these variables to their absolute paths (not contents):

- MOBSTER_PG_ADMIN_PASSWORD_FILE
- MOBSTER_PG_MIGRATOR_PASSWORD_FILE
- MOBSTER_PG_RUNTIME_PASSWORD_FILE
- MOBSTER_API_ENV_FILE (existing runtime configuration, no admin/owner secrets)
- MOBSTER_SEARCH_DATA_DIR (existing persistent search data directory)

Set MOBSTER_LOCAL_UID and MOBSTER_LOCAL_GID to the numeric owner of the private
secret files (defaults 1000:1000); the one-shot admin container reads only those
files without root privileges.

The protected API and worker environment must set DATABASE_URL to postgres:5432,
database mobster, login mobster_runtime, and its own authenticated password
(properly URL-encoded or libpq conninfo). Preserve production cursor,
token, passkey, Firebase compatibility, provider and feature settings only at
approved cutover. Synthetic secrets at staging. The startup check rejects an
accidentally copied Neon or administrator DSN before connecting; exact ledger
and restriction checks must pass. Start with one API process, six pooled
connections and an independent realtime socket; tune using measurements.
Never put secrets in source, chat or command history.

From the repository root:

    dc() { docker compose -f deploy/selfhost/compose.yaml -f deploy/selfhost/compose.postgres.yaml "$@"; }
    dc config --quiet
    dc up -d --wait postgres
    dc build db-admin
    dc run --rm db-admin bootstrap
    dc run --rm db-admin migrate
    dc run --rm db-admin verify

Bootstrap refuses any existing application tables or roles. Diagnose failures;
do not force reinitialization or delete volumes. Migrate only the isolated
target; no implicit schema changes at API launch. Verify checks actual
independent runtime login, schema ledger, FORCE RLS, non-owner control and
read-only operator/ledger tables. After target and configuration validation:

    dc build api
    dc up -d api

Reuse the existing selfhost README's ingress/search process. For a separately
authorized upload worker, combine compose.yaml, compose.postgres.yaml,
compose.worker.yaml and compose.postgres.worker.yaml, then start it explicitly.
Validate source/target leases and storage version grants first. Do not run
workers against two writable copies. No Stories, DM, Live or private-signup
switch is activated, and no live media supervisor is started by this overlay.

## Backup and cutover gates

Portable CI uses generated fixtures and validates the real PostgreSQL 18
container, independent roles, RLS, Unicode tags, LISTEN/NOTIFY and a real
pg_dump/pg_restore rehearsal. It is not production backup or performance proof.

1. Confirm free VM terms, data location, real network/capacity, and an
   approved encrypted off-host backup destination. No chargeable trial resources.
2. Verify exact source ledger/optional schemas/extensions/ACLs, ensure admin
   can export every FORCE RLS-protected record. Verify PG18 compatibility,
   image/architecture, actual API/worker startup, and measured disk/WAL headroom.
   Rehearse restore with synthetic data before transferring production data.
3. Verify Neon reset/headroom. Freeze all mutation entrypoints and old workers,
   including scheduled jobs. Maintain a consistent single-writer model; keep
   pending uploads and old source intact. No partial export of auth/content.
4. Transfer one complete encrypted checked snapshot with an authorized
   source role able to read all data. Restore into the prepared empty target,
   not the fixture DB. Preserve role ownership, ACLs, sequences, migration
   checksums, RLS, object references and user/session/passkey identities.
   Apply intended pending schema migration and runtime grants using independent
   owner, not the app. Do not put user data into CI, public GitHub or an
   unapproved service.
5. Start target API without production writes. Verify health, readiness,
   synthetic smoke, runtime authorization, realtime, API origin/cert; test
   ongoing uploads and media on separately permitted synthetic fixtures.
6. Switch the existing API origin upstream, then allow new writes only after
   a controlled go/no-go decision. Rollback before admitting writes can
   revert the route/config. After new writes, safe rollback requires consistent
   reverse migration/reconciliation; do not merely point at the stale DB.
7. Verify device flows, work queues, search, passkeys, notifications, budgets,
   media, restore and erasure policies. Retain old source and tested encrypted
   backup until explicit owner-approved decommission. Do not fake workload to
   avoid OCI idle reclamation.

The first PostgreSQL 18 rehearsal exposed the previously undeployed migration 121
expression-index helper lookup under the restricted maintenance search path.
The migration binds its creation schema; older deployed migrations remain immutable.

No cloud account, instance, object bucket, migration of user data, production
deployment or APK is created by this packaging.

## Encrypted database backup and recovery (P4)

This is an explicit host-side tool, not a configured live service. The
database snapshot covers SQL data only; it does not include media objects,
external provider contents, search indexes or host secrets. Source must remain
available until recovery succeeds. The backup script streams a complete custom
PostgreSQL 18 archive directly into authenticated age encryption, checks both
pipeline processes, publishes ciphertext and a SHA-256 manifest together by
same-filesystem rename, rejects an unmounted destination and overlapping runs,
and does not automatically delete prior backups. The archive is not considered
recoverable solely because the encryption and checksum succeeded.

Prerequisites: a confirmed zero-cost independently hosted/mounted backup
filesystem (not the OCI boot volume; a second directory on the same disk is
not an independent copy), a trusted admin-operated Linux host with Docker's
local socket, GNU coreutils, util-linux, age, and an explicit existing Compose
project. Mount the destination before invocation, make its root mode 0700
owned by the invoking operator, and confirm actual available space, filesystem
semantics (flock, atomic directory rename, durable sync), quota and retention
terms. If this cannot be provided, keep automated backup activation blocked.
Use a separately held offline age identity; verify its public recipient and
test recovery before scheduling. The private decryption key must not be on the
backup writer, in Git, or included in the archive.

    bash deploy/selfhost/backup-postgres.sh mobster /mnt/approved-backup age1PUBLIC_RECIPIENT

Replace both the example project and recipient with the verified actual values.
The script does not mount, create a cloud account, send data to an arbitrary
URL, or accept a source DSN. It requires the local Docker socket and fixed
`postgres` service/database, taking a snapshot as its local PostgreSQL
administrator to include FORCE RLS rows. Only the operator/timer may use the
Docker socket; it is not exposed to API or worker. Timeout or lock failure
publishes no successful backup; check for an orphaned server-side dump and
partial hidden staging directory after a host crash before retrying.

After a real encrypted recovery rehearsal, configure a host timer (not GitHub
Actions) for one low-traffic daily run using the exact absolute script path,
Compose project, mount and vetted recipient. Use a local restricted environment
file to point Compose at existing secret-file *paths*. Set an explicit
working directory, bounded runtime, no retry storm, and alert if the last
completed/verified backup exceeds the accepted recovery-point objective or a
run exits nonzero. Check usage before enabling daily retention; a 24-hour RPO
is a proposed target, not a guarantee. Confirm storage budget and independently
verified restore before deleting any retained generation. Do not create a paid
backup destination, disable quota protections or rely on provider snapshots alone.

Recovery: create a separate private empty PostgreSQL 18 environment with the
same verified extensions/ICU and independently generated role credentials.
Inspect the archived schema/ledger and provenance, verify the SHA-256 manifest
on authorized storage, then decrypt with the offline recovery identity in a
controlled restoration workspace. Use PostgreSQL 18 tools and restore only
into the isolated empty database with independently bootstrapped owner/runtime
roles. Example uses the existing disposable CI target naming, not the running
production database:

    set -o pipefail
    (cd "$verified_bundle" && sha256sum -c SHA256SUMS)
    age --decrypt --identity "$offline_identity" "$verified_bundle/database.pgdump.age" |
      dc exec -T postgres pg_restore -U postgres --role=mobster_migrator \
        --no-owner --no-privileges --exit-on-error --single-transaction \
        -d mobster_rehearsal_restore
    dc run --rm db-admin migrate --database mobster_rehearsal_restore
    dc run --rm db-admin verify --database mobster_rehearsal_restore

The `dc` function must be bound to that isolated environment and project;
the database must already exist, be empty and owned by the migrator.
A restore failure leaves the target quarantined, not a partially admitted
production server. Do not restore arbitrary grants or the source cluster's
global users; reconstruct and verify required roles, function privileges,
row-level policies and immutable migration checksums. Reconcile sequences,
row counts by approved aggregate, auth/session/passkey continuity, private
media references, outbox/queue leases, and isolated synthetic device flows;
record actual backup size/time and recovery time, check remaining disk/WAL.
A database backup alone cannot guarantee availability of its object keys.
Recover media via its separately authorized inventory and recovery plan.

The portable CI now exercises this exact tool with a disposable bind mount
and generated key, rejects an absent source and non-mounted path, verifies
the ciphertext checksum, decrypts into the existing isolated restore, and
checks restricted runtime access, private content, Unicode and LISTEN.
No real backup, provider account, timer, production migration or real user
data is involved. A CI bind mount is only a fixture, not independent storage.

References: [PostgreSQL 18 pg_dump](https://www.postgresql.org/docs/18/app-pgdump.html),
[pg_restore](https://www.postgresql.org/docs/18/app-pgrestore.html),
[age CLI](https://github.com/FiloSottile/age/blob/main/doc/age.1.ronn).

## Admission and rollback boundary (P4b)

The portable Compose overlay requires restricted runtime readiness in the
existing /ready dependency response. It enables
`MOBSTER_REQUIRE_RESTRICTED_RUNTIME=true`; a failed actual runtime-role
check now makes the response 503 even if database, schema, storage and
passkeys otherwise pass. Legacy Render stays unchanged unless separately
configured. Keep /health as shallow process liveness, not permission to
serve traffic. Startup already invokes `mobster.portable_db check-api`.
At cutover, require both checks, verify the complete /ready dependency body,
and use a single explicit bounded operator probe (the existing readiness
also requests object-storage metadata, so do not add a high-frequency
external timer). Do not expose diagnostic details or assume this replaces
authorization or a full integration rehearsal.

Rollback is safe only under an explicit writer-state boundary:

| State | On failed readiness or smoke | Automatic action |
| --- | --- | --- |
| Candidate isolated, no writes admitted | Leave current origin and workers unchanged; stop candidate | Reject promotion; no DNS or data mutation |
| Same authoritative database, compatible schema and previous image verified against it | Restore prior immutable API/config only after route/worker admission checks | Eligible for future guarded rollback, not wired here |
| New database accepted a write, migration not backward compatible, or writer status unknown | Freeze admission and reconcile authoritative data/media/queue state before any reversal | Refuse automatic rollback |

Record exact source/target image digests, configuration version (never secret
contents), migration ledger and backup restore receipt before promotion.
Check current writer/worker leases and route generation; retain previous
recovery state. A failed smoke is not permission to restore an older DB or
run down-migrations. On a shared schema, old binaries must pass the current
schema/readiness contract before routing traffic to them. Never concurrently
enable worker claims for two independent database copies. Source tests
exercise readiness decisions only; actual OCI ingress switching, load testing,
writer fencing and automated rollback execution remain deployment gates.
