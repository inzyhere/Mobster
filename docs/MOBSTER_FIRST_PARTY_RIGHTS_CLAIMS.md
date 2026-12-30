# First-party rights claimant evidence intake

Migration 142 adds a default-off authenticated claimant workflow for verified
Mobster uploads. It is deliberately not a legal determination, automated
copyright takedown, universal content matching system, or substitute for a
rights-holder dispute process. An identical file can be licensed or otherwise
authorized for more than one creator.

## User flow
- More account options → Rights claims. Select an existing current approved
  reference belonging to the authenticated creator (actual independent accepted
  rights declaration, current verified source version, active public account).
- Review a bounded page of exact matching public, independently eligible uploaded
  files. No external video/audio, private profile content, direct media URL or
  secret digest is returned; blocked account pairs are excluded.
- Provide a concise claim statement, separate evidence document SHA-256 and explicit
  authority attestation. The Android picker computes the digest locally from a
  selected PDF, text or image evidence file (at most 16 MiB). It never uploads
  that evidence document. A digest and self-reported statement are not proof.
- Submit records a claim only. Same exact repeat is idempotent; conflicting
  submissions require review. The claimant can list and withdraw their own current
  claim, with revision checking. No generic report, copyright takedown,
  publication/rights/account mutation or operator impersonation occurs.

## Server boundaries
Consumer endpoints are default off behind `MOBSTER_RIGHTS_CLAIM_READY=true`:
GET references, GET exact candidate page, GET claims, POST claims, POST exact claim
withdrawal, all under `/v1/me/rights/`. Native bearer digest and active assured
session are rechecked inside the narrow SQL functions. Claim submission locks
the approved reference, both affected public account rows in UUID order and
current verified source/candidate snapshots; rechecks bearer after acquiring
locks. Cap 10 new claims per claimant per day with local/global API rate limits
and fail-closed DB admission. The table is not directly accessible by runtime
roles; the statement and evidence digest are not echoed in list or submit
responses. Claim expiry is enforced at read and mutation time; 90-day retention,
bounded physical cleanup on authenticated demand (up to 100 rows per batch, at
most one batch per minute per relay). A dormant service might delay physical
cleanup; keep retention enabled independently of intake until all expired records
are physically cleared.

Explicitly grant EXECUTE only on the five claimant-facing SQL functions
`mobster_rights_claim_refs(bytea,uuid)`,
`mobster_rights_claim_candidates(bytea,uuid,uuid)`,
`mobster_rights_claim_list(bytea,uuid)`,
`mobster_rights_claim_submit(bytea,uuid,uuid,bigint,text,bytea,boolean)`,
`mobster_rights_claim_withdraw(bytea,uuid,bigint)` to the already restricted
API role. The existing bounded maintenance relay needs EXECUTE on
`mobster_rights_claim_expire()` and `MOBSTER_RIGHTS_CLAIM_RETENTION_READY=true`.
No paid resource, independent worker, privilege broadening or live activation
is implied. Operator claim queue and scoped evidence-read/adjudication need a
separate proof-bound implementation before enabling public claimant intake.
