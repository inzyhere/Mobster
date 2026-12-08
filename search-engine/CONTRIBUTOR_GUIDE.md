# Mobster Search Node — contributor quick start

This guide is for an operator who has a Linux/macOS machine with a stable internet connection and is willing to run a crawler, store its archive/index, and maintain the process. A phone is not a suitable always-on production host.

## Current limitations — read first

- This is an experimental local node, not a production search service.
- The API intentionally binds to loopback only. Do not expose it to the public Internet or use port forwarding/reverse proxies to bypass this restriction.
- There is no live seed directory, no configured public peer, no automatic public peer discovery, and no shard replication.
- The Android client has no configured public endpoint. Running this guide does not make Mobster's Web tab live.
- Crawling is not unrestricted: the crawler enforces URL safety and robots policies. Operators are responsible for lawful, respectful crawl scope, resource limits, and promptly stopping the worker if a site owner objects.
- Do not run the crawler on a metered/limited connection or a machine whose storage you cannot monitor.

## 1. Build

Install a Rust toolchain compatible with the workspace's declared rust-version (1.85 or newer), then:

~~~sh
cd search-engine/node
cargo build --release
~~~

The executable is target/release/mobster-search.

## 2. Initialize persistent node state

Choose a durable data directory with enough free disk space. The directory stores the Tantivy index, crawl frontier, WARC archive, peer registry and private node identity.

~~~sh
./target/release/mobster-search init ./data
~~~

Back up the data directory securely. In particular, data/node-ed25519.key is the node's private identity. Never upload it, commit it, send it to another operator, or include it in an advertisement. Losing it means losing that node identity; restoring it from a secure backup preserves the identity.

On Unix, the private key must be a regular file with no group/other permissions (normally mode 0600). If the node refuses to load it because permissions are too broad, inspect the file and run:

~~~sh
chmod 600 ./data/node-ed25519.key
~~~

Do not replace the key just to silence a permissions error.

## 3. Add crawl seeds

Create a plain-text file with one public page URL per line. Use sites that permit crawling and start with a small, curated list.

~~~text
https://example.org/
https://www.rust-lang.org/
~~~

Queue the seeds:

~~~sh
./target/release/mobster-search seed-file ./seeds.txt ./data
~~~

The command reports how many safe public URLs were accepted. Rejected URLs are not queued.

## 4. Run the crawler

Start the continuous worker with one seed URL and the same data directory:

~~~sh
./target/release/mobster-search crawl-daemon https://example.org/ ./data
~~~

The worker also processes other URLs already queued in the frontier, including URLs discovered while crawling and those added with seed-file. It indexes newly archived pages incrementally. Press Ctrl+C to stop cleanly after the current request.

Start with a small seed set and watch CPU, memory, network use and disk growth. The worker is intentionally single-worker; do not start multiple crawler daemons against the same data directory.

## 5. Run the local API

In a separate terminal on the same machine:

~~~sh
./target/release/mobster-search serve ./data
~~~

It listens only on 127.0.0.1:8787. This restriction is deliberate.

Check the local endpoints:

~~~sh
curl -fsS http://127.0.0.1:8787/healthz
curl -fsS http://127.0.0.1:8787/status
curl -fsS 'http://127.0.0.1:8787/v1/search?q=rust&page=0&limit=10&kind=web'
~~~

/healthz checks that the API responds. /status reports indexed document count, crawl frontier counts, archive size and checkpoint state. A healthy API does not imply a useful or fresh index; inspect the document count, completed/failed frontier counts and archive freshness too.

## 6. Peer exchange is not enabled for public hosting yet

The CLI can export and import signed advertisements and make local trust decisions:

- peer-advertise creates a signed public advertisement.
- peer-import stores a valid advertisement as an untrusted candidate.
- peer-list shows local peer states.
- peer-approve is the explicit trust transition.
- peer-revoke revokes local trust.

However, the node currently refuses non-loopback API binding. Do not advertise a made-up URL, import random endpoints, or assume that a signed advertisement means a node is safe or reachable. These commands are for local protocol development and tests until public TLS hosting, network-level abuse controls, and independent security review are complete.

## 7. Stop, update and preserve data

Stop the crawler and API with Ctrl+C. Back up the entire data directory before updating the binary. Keep the private key private and preserve the WARC archive; the index can be rebuilt from the archive if necessary.

Before contributing a node to any future public network, operators will need documented resource budgets, a reachable HTTPS deployment, health monitoring, abuse reporting and a clear opt-in process. None of those public-network operations are available yet.
