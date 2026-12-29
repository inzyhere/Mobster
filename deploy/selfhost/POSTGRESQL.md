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
