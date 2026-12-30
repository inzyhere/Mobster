# Human review of first-party claimant assertions

Migration 143 adds default-off, proof-bound review of claims submitted through
the authorized first-party flow (migration 142). The operator view is limited
to current submitted unexpired claims, active public claimant/source and
candidate, and independent/non-self review. Exact detail and actions recheck
the source and candidate identity, verified version, matching digest, approved
reference revision, accepted rights declaration, and privacy/block/transition
state under account/reference/media locks. A stale or withdrawn claim cannot
be inspected or adjudicated via this lane.

- GET list and exact detail reveal claim IDs and coarse scoped status, not
  statements, document hashes, personally identifying contacts or media.
- POST exact evidence read requires fresh same-transaction signed operator
  admission and action-bound step-up. It reveals only the claimant's own
  unverified bounded assertion and evidence-document digest. A five-minute
  session/claim/review revision-bound receipt must exist before another
  separately stepped-up triage action. Neither the underlying document nor
  any media is retrieved.
- Triage can record needs documentation, reviewed no action, or referral
  required for a *separate* human policy-review workflow. The immutable
  review event does not create a report, impose a hold, change rights,
  remove content, contact claimant/creator or decide legal infringement.
  The claimant sees the coarse result/reason in their own claim list.
- Withdrawal and expiration invalidate new evidence and action requests.
  The existing authenticated-demand maintenance cleanup removes expired
  evidence-review receipts and expired claim records in bounded batches.
  History retains only opaque action identifiers, revisions and enumerated
  policy reason; never the claimant statement or document digest.

Enable only after actual isolated PostgreSQL and Android/device verification.
Explicitly grant EXECUTE on four operator-facing functions to the restricted
operator runtime:
`mobster_operator_claim_list(uuid,bytea,uuid)`,
`mobster_operator_claim_detail(uuid,bytea,uuid)`,
`mobster_operator_claim_evidence(uuid,bytea,uuid,bytea)`,
`mobster_operator_claim_decide(uuid,bytea,uuid,bytea)`. No direct access to
claim or review tables or internal helpers. Set
`MOBSTER_OPERATOR_CLAIM_REVIEW_READY=true` only after verification; claimant
intake and retention are separately gated. New intake also requires the configured operator review and retention lanes; existing own claim list and withdrawal stay available with the claimant access gate if intake closes temporarily. No new paid service. Claim result
is visible on refresh; no unverified push-delivery claim is made.
