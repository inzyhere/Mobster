# Mobster Search Engine

This directory is an isolated, standalone search-engine project for Mobster.

**Status: architecture and feasibility phase. Not production-ready.**

## Non-negotiable constraints

- Zero expenditure: no paid APIs, hosting, storage, subscriptions, trials that require payment details, or surprise billing.
- No Render dependency.
- No search workload, index storage, or crawler work on Mobster users' phones.
- No dependency from video playback, downloads, authentication, or the existing Mobster backend on search availability.
- One stable search API contract. Multiple independently operated nodes may implement that same contract.
- Performance and coverage must be measured before the Android app integrates the engine.

## Current direction

Investigate a federation of complete search nodes rather than a single central index or a DHT-partitioned global index.

Each node owns its crawler, durable document archive, local full-text index, ranking, and HTTP API. Trusted nodes can exchange immutable crawl shards and answer federated queries. The Mobster client uses one API contract and can query a changing set of healthy nodes.

This is a design direction, not a claim that a reliable volunteer network already exists.

## Read next

- [Architecture and feasibility gates](ARCHITECTURE.md)
