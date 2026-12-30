# Rights candidate triage

Migration 141 adds an append-only, exact-candidate review lane, separate from
a claim, takedown, copyright determination or content moderation decision.
The existing registry holds verified hashes of already available,
independently rights-cleared first-party uploads. Exact identical bytes are
not evidence of infringement; a licensed duplicate, valid permission or
common material may match.

- GET `/v1/admin/references/{referenceId}/matches/{contentId}` returns coarse
  candidate review metadata only after an exact signed owner request.
- POST the same path plus `/review` with both expected revisions, one of
  `needs_rights_evidence` or `reviewed_no_action`, and that action's enumerated
  reason. This consumes a new action-bound step-up and writes an immutable
  event. It never changes content, publication, rights, safety or account state.
- Both functions independently verify same-transaction signed admission,
  still-valid approved reference, independent accepted declaration,
  immutable matching upload bytes, current public/active source and candidate
  accounts, non-self review, and no pending privacy transition. Neither returns
  the source version, hash, media URL or documentary evidence.
- A changed immutable candidate version or reference revision marks the
  previous review stale; a re-review requires the exact current revisions.
  Review history remains immutable and tampering with the event log is denied.
- A candidate marked for documentation needs actual rights evidence through
  a separate claimant/report and human decision workflow. A fingerprint alone
  must never trigger automatic hold, deletion or a claim against the creator.

Enable only after migration and verified native client with
`MOBSTER_OPERATOR_RIGHTS_CANDIDATE_READY=true`, and explicitly
GRANT EXECUTE on only `mobster_operator_candidate_detail(uuid,bytea,uuid,uuid)`
and `mobster_operator_candidate_review_write(uuid,bytea,uuid,uuid,bytea)`
to the already restricted operator runtime role. Do not give the role
direct table write/SELECT access or execute on the internal snapshot helper.
No external content is fetched and no paid service is required. This is
exact SHA-256 matching, not a perceptual fingerprint network or a universal
Content ID-equivalent service.
