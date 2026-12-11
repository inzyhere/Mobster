# Mobster persistent host release path

This packaging targets a dedicated Linux host with Docker Engine and Compose v2.
It is not a deployment or proof of performance. It intentionally does not use
Render's limited free services, provision paid resources, run migrations,
modify DNS, or enroll a user's personal device as a node.

## Preconditions

- A persistent host whose operator explicitly authorizes the workload, with
  enough measured RAM, CPU, disk and bandwidth for the real corpus.
- A reviewed database at the expected migration version, and separate runtime
  credentials. Never put secrets in this repository or the search container.
- An existing dedicated data directory on persistent storage, accessible by UID
  10001, with an existing node identity/index or an explicitly approved initial
  index initialization. Preserve existing identity keys and archive backups.
- HTTPS ingress forwarding to 127.0.0.1:8080; the Rust port must not be published.
  Configure a trusted ingress which replaces untrusted forwarded-address headers.
  Disable request-query logging where possible: search queries may be sensitive.
- Review the host's storage and transfer limits before adding real crawl data.

## Prepare on the authorized host (not run by this change)

Create a private API environment file outside the checkout, with the existing
required runtime settings (DATABASE_URL and MOBSTER_CURSOR_SECRET_HEX) and any
approved authentication/storage configuration. Do not include migration admin
credentials. Protect the file with restrictive permissions.

Set MOBSTER_API_ENV_FILE and MOBSTER_SEARCH_DATA_DIR to absolute paths. Keep
MOBSTER_SEARCH_GATEWAY_ENABLED=false during initial startup.

From the repository root, use:

    docker compose -f deploy/selfhost/compose.yaml config --quiet
    docker compose -f deploy/selfhost/compose.yaml build
    docker compose -f deploy/selfhost/compose.yaml up -d api

For a genuinely new, empty data directory only, explicitly initialize the node:

    docker compose -f deploy/selfhost/compose.yaml run --rm search init /data

Do not run init as a repair for lost identity or corrupted state. Recover the
original identity/archive instead. Populate the index using the existing
bounded Common Crawl import or robots-aware crawler/ingestion commands
documented in search-engine/node/README.md. Do not seed fake records in a
public index. Measure disk usage before and after bounded batches.

    docker compose -f deploy/selfhost/compose.yaml up -d search
    docker compose -f deploy/selfhost/compose.yaml exec search curl -fsS http://127.0.0.1:8787/status

Verify document count and actual relevant results on representative queries.
Process health alone does not indicate corpus readiness. Only then explicitly
enable MOBSTER_SEARCH_GATEWAY_ENABLED=true and recreate both services together
(they share a network namespace). Check the gateway via the HTTPS ingress with
the repository release_check command. Configure Android's search API origin
only after it passes. No public port 8787, status route, or peer endpoint is
exposed by this packaging. The platform API remains independently usable if
the search container stops.

## Limits and open blockers

The images have not been built; Rust dependency/toolchain resolution, container
startup, ingress and search quality remain unverified. No automatic crawler,
snapshot, public peer advertisement or storage cleanup is started here. Choose
a bounded ingestion and backup policy after the real host capacity is known.
The repository has no Cargo.lock at the time of this change; pin resolved
dependencies after the first successful reviewed build. An initial single-host
deployment is not a guarantee of global coverage or millions-user throughput.
Do not enable paid upgrades or overage-billed storage without explicit approval.

## Optional upload worker

The separate `deploy/selfhost/compose.worker.yaml` packages the existing ClamAV/FFprobe worker without public ports. Set MOBSTER_WORKER_ENV_FILE to a protected environment file outside the checkout with the runtime database and scoped storage credentials, and MOBSTER_CLAMAV_DATA_DIR to an existing private persistent directory writable by UID 10001. Start only after reviewing the schema, credential scope, host capacity and signature download allowance. Build with `docker compose -f deploy/selfhost/compose.worker.yaml build`; explicit startup is `docker compose -f deploy/selfhost/compose.worker.yaml up -d`. Automatic restart and staging cleanup are disabled in this initial deployment configuration. The worker checks schema and bucket before processing; unavailable scanner tools pause claims rather than exhausting retries. Existing signatures may be refreshed by the worker. The read-only `python -m backend.mobster.release_check --worker` checks local tools and bucket reachability, not write permissions or a completed scan. No host or worker is deployed by these files.
