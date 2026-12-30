# Recipient-only appeal and claim status push

Migration 144 queues new appeal resolutions and claim review events as
separate opaque status hints. It does not forge a social activity actor,
duplicate hold/release notices, or backfill historical decisions. Each event
targets at most 16 currently assured, unrevoked native device bindings. The
existing push dispatcher reuses the bounded lease/retry/expiry logic; claim
withdrawal suppresses pending hints, and a stale/superseded/expired/withdrawn
claim cannot authorize notification display.

FCM receives only the mobster.native.status.v1 schema and two opaque UUIDs,
never the destination, case/claim identity, person, policy, reason or statement.
The recipient client verifies current owner, exact binding and native session,
and requests /v1/me/status-updates/{eventId}/push?bindingId={bindingId}.
The definer resolves only account_status or rights_claims for its current
recipient and still-current event. Generic notification text contains no
private details; tapping opens the authenticated account's appropriate
screen, not a cross-account link. Old clients ignore the new schema.
Provider acceptance is not OS receipt, and an already in-flight push cannot
be recalled; the current recipient authorization prevents stale display.

Enable only after migration and verified Android client. Explicitly grant
EXECUTE on mobster_status_push_destination(bytea,uuid,uuid) to the API and
mobster_status_push_expire() to the existing maintainer. The trusted
existing dispatcher needs scoped SELECT/UPDATE on mobster_status_push_job
and its already scoped native binding/session privileges; no direct event
insertion or claim/appeal evidence table access. Keep
MOBSTER_STATUS_PUSH_RETENTION_READY=true after rollout, and enable
MOBSTER_STATUS_PUSH_READY=true only with the existing native push delivery
gate and correct verified client. Authenticated demand cleanup expires
opaque event/job metadata after their short delivery window plus one day in
bounded batches; no new paid service. Device delivery remains an actual
end-to-end verification requirement.
