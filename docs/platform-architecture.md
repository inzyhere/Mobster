# Mobster platform architecture

**Status:** Accepted as the target architecture; implementation is incremental.  
**Scope:** Android, iOS, web, creator tools, and internal admin/manager/employee applications.

## Product and architecture rule

Mobster is one platform with multiple clients. Core identity, authorization, business rules, data ownership, and workflows belong behind platform-neutral backend contracts. A client is a presentation and interaction layer, not the authority for business rules or permissions.

Do not interpret this document as a claim that all listed services or clients already exist.

## Target topology

```text
Android       iOS       Public web       Admin / Manager / Employee
   \            |           |                    /
    +-----------+-----------+-------------------+
                         |
                Versioned Mobster API
       TLS · token verification · authorization
       validation · rate limits · audit context
                         |
             Modular backend (start as one
                 deployable application)
                         |
       +-----------------+------------------+
       |                 |                  |
    Identity          Social             Discovery
    & access           & creators         & intelligence
       |                 |                  |
       +-----------------+------------------+
                         |
       Data adapters · cache · object storage
       search · queues/events · observability
                         |
              Replaceable infrastructure
```

The media playback/extraction engine remains a separate subsystem. Backend outages must not unnecessarily block local playback or provider-approved playback paths.

## 1. Client boundaries

- Android, iOS, web, and staff panels consume documented, versioned APIs.
- Clients do not connect directly to production databases for shared business workflows.
- Client-side validation improves usability but is never a security boundary.
- Shared API schemas and generated client models may be used; platform UI and platform-specific capabilities remain native to each client.
- Keep network DTOs separate from UI models and persistence models.
- Support offline-first behavior where it makes sense, with explicit sync, conflict, and deletion semantics.

The existing Android app currently uses Firebase Auth and Firestore directly for its initial private profile flow. This is a transitional implementation, not the desired permanent cross-platform contract. Migrate feature-by-feature behind repositories and API adapters; do not perform a risky all-at-once rewrite.

## 2. Backend structure: modular monolith first

Start with one deployable backend organized into strict modules. Each module owns its business rules, validation, authorization requirements, and data access interfaces.

Initial bounded contexts:

- **Identity:** Mobster account identity, sessions, account lifecycle, linked sign-in providers.
- **Access control:** roles, permissions, scoped memberships, policy evaluation.
- **Profiles:** private account data and separately governed public profiles/usernames.
- **Social:** follows, blocks, likes, comments, communities, notifications.
- **Creator:** channels, uploads, publishing, creator analytics.
- **Discovery:** provider discovery metadata, search orchestration, recommendations.
- **Media catalog:** normalized references and provider-specific metadata; playback remains isolated.
- **Administration:** moderation, reports, audit trails, operational controls.
- **Workforce:** staff membership, team/department assignments, delegated operational permissions.

Modules communicate through explicit interfaces and domain events, not by reaching into another module's tables or internal classes. Split a module into a separately deployed service only when scale, fault isolation, team ownership, or deployment cadence justifies the operational cost.

## 3. Identity and authorization

- Use one stable Mobster principal ID across clients. Firebase UID can serve as the initial identity-provider subject, behind a Mobster identity abstraction.
- Verify identity-provider tokens on the server for API requests. Never trust a client-supplied UID, role, permission, or staff designation.
- Authentication answers **who signed in**. Authorization answers **what this principal may do, to which resource, and within what scope**.
- Use permission-based authorization with scoped role assignments, not scattered checks for a single role string.
- Support platform roles and organization/team-scoped memberships separately.
- Admin, manager, and employee access must be least-privilege, revocable, auditable, and enforced server-side.
- Privileged role grants and changes are server-controlled, require stronger verification where appropriate, and generate audit events.
- Do not expose staff-only endpoints or data to ordinary user clients.

A person may have more than one context (for example, a normal Mobster account and a staff membership). Keep those grants explicit; do not automatically make every employee an administrator.

## 4. API contract

- Begin with REST/JSON under `/v1`; publish an OpenAPI specification before exposing endpoints to multiple clients.
- Use stable resource identifiers, pagination, filtering limits, consistent error envelopes, and idempotency keys for retryable mutations where appropriate.
- Validate input and enforce authorization at the server boundary.
- Additive changes are preferred within a version. Breaking changes require a new version or a planned migration window.
- Never expose Firestore collection paths or internal database document shapes as the public API contract.
- Use server-sent events, WebSockets, or push delivery only where a real-time product requirement justifies them; define reconnect and authorization behavior.
- Keep API responses minimal and privacy-classified. Never return email, phone, credentials, private history, or internal moderation data from public profile endpoints.

## 5. Data and infrastructure portability

- Firebase remains the initial implementation choice because the project already has Firebase Auth and Firestore configured.
- Application modules depend on repository/data-access interfaces, not Firebase SDK types.
- Keep provider-specific database operations inside infrastructure adapters.
- Use schema/version fields and explicit migration plans. Do not assume Firestore is the permanent database.
- Avoid premature database sharding, multi-region complexity, and microservices. Measure actual bottlenecks first.
- Add cache, queues, search infrastructure, object storage, and background workers when workload requirements justify them.
- Design for backup, restore, retention, export, deletion, and data residency requirements from the start.

## 6. Privacy and security

The privacy/security baseline is mandatory alongside this architecture.

- Public profile data is separate from private account data. Email and phone are never public profile fields.
- Collect the minimum data required; private history and recommendation signals are not synced without user consent.
- TLS protects data in transit. Use provider encryption at rest plus application-level encryption for selected sensitive fields where threat model and query requirements permit.
- Keep key management separate from ciphertext; use managed key services for server-side encryption keys and Android Keystore / Apple Keychain or Secure Enclave capabilities for device-held keys as appropriate.
- End-to-end encryption is a distinct protocol and must not be claimed until designed, implemented, independently reviewed, and tested.
- Store secrets outside source control. Never log access tokens, passwords, private contact data, message contents, or encryption keys.
- Enforce rate limits, abuse controls, audit trails, and least privilege at the backend boundary.

## 7. Reliability and scale

- Keep playback independent from social API latency and availability.
- Use bounded timeouts, retries with backoff, circuit breakers where useful, and graceful degradation.
- Move non-interactive work (notifications, media processing, aggregation, moderation pipelines) to background jobs/events when justified.
- Make event consumers idempotent; plan for duplicate and delayed delivery.
- Instrument latency, error rates, saturation, queue depth, and security-relevant events without collecting unnecessary personal data.
- Set service-level objectives only after measuring real usage and establishing operational capacity.

## 8. Delivery sequence

1. **Architecture contract:** module boundaries, identity model, permission model, API conventions, data classification.
2. **Server boundary:** introduce the first authenticated Mobster API endpoint and server-side token verification.
3. **Identity/profile migration:** move profile reads/writes behind the API; establish separate private and public profile models and trusted username reservation.
4. **Authorization foundation:** scoped permissions, staff memberships, audit events, and security tests before staff panels.
5. **Social APIs:** follows, blocks, likes, comments, notifications with privacy-aware rules.
6. **Cross-platform clients:** web and iOS consume the same API contract.
7. **Operations panels:** separate admin, manager, and employee experiences with narrowly scoped permissions.
8. **Scale selectively:** background processing, caching, search, service extraction, and infrastructure changes based on measured demand.

## Non-goals for the first release

- No microservices fleet before there is a concrete need.
- No direct database access from future web/iOS/staff clients.
- No client-controlled role assignment.
- No automatic upload of contacts or private engagement.
- No billing activation or paid infrastructure without explicit approval.
- No claim that future clients, APIs, E2EE, or staff panels are implemented until they exist and are tested.


## Current implementation checkpoint

The first Firebase HTTP function boundary now exposes a small v1 contract:

- `GET /v1/health`: public liveness response; contains no account data.
- `GET /v1/me`: requires a Firebase ID token in the Authorization Bearer header, verifies revocation status server-side, and returns only the Mobster principal ID.
- `POST /v1/me/username`: derives the account UID from the verified token and atomically reserves a case-insensitive username in a Firestore transaction. A separate public profile is created with private visibility and discoverability disabled by default. Username reservation records and public-profile writes are server-only; clients cannot read or claim reservation keys.
- Public-profile editing, visibility changes, and username lookup/search endpoints are not implemented yet. The current milestone establishes ownership and safe defaults, not a finished social discovery experience.

This is an initial identity/API boundary, not yet a full domain API or a production deployment. The matching [OpenAPI v1 contract](openapi-v1.yaml) documents the implemented routes. Browser origins are denied unless explicitly listed in the MOBSTER_ALLOWED_WEB_ORIGINS environment variable. Native clients without an Origin header can call the endpoint. See the implementation and tests in the functions directory.

The legacy admin bootstrap callable now uses a server-side UID allowlist configured through MOBSTER_BOOTSTRAP_ADMIN_UIDS rather than embedding an email address in source. Keep that variable out of source control and grant only explicitly approved operator UIDs.
