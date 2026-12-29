# Encrypted personal-message pilot release gate

Scope: two or three explicitly admitted Mobster accounts. Prefer two dedicated
synthetic accounts, A and B (public and private), plus the consenting owner
account O if needed; D is a non-admitted control. Do not inspect existing
real messages, identities or imported history. Use two independent Android installations, and a third
installation (or a clean emulator) for A's additional device. Never reuse a real user's account except the explicitly consenting owner;
never reuse keys outside their normal device. Use test content only.

## Operator configuration (not enabled by this source change)

On an isolated/staging deployment with migrations 108 and 109 applied:

- `MOBSTER_DM_ENABLED=true`
- `MOBSTER_DM_REVIEWED_ENABLED=false`
- `MOBSTER_DM_PILOT_ENABLED=true`
- `MOBSTER_DM_PILOT_ACCOUNTS=<A account UUID>,<B account UUID>[,<O account UUID>]`
- Keep `MOBSTER_DM_DEVICE_LINKING_ENABLED` and
  `MOBSTER_DM_HISTORY_TRANSFER_ENABLED` false initially; enable separately
  for steps below only after basic delivery succeeds.

Do not use usernames, wildcard IDs, session IDs, or a list larger than three.
The server rejects missing, malformed, duplicated or oversized account lists.
Only A, B and O (if configured) see the messaging capability; peer routes reject every other
account, and existing inbox, sync and acknowledgement routes are restricted
to the admitted accounts. Do not enable the reviewed production flag as a shortcut.
Disable the pilot flag to stop access without altering normal social features.
Remove pilot config after verification. This is not a production security audit.

## Actual device acceptance procedure

Record build SHA, API deployment SHA, Android OS versions and pass/fail for
each test. Redact tokens, keys, phone numbers and message text from logs.
Use disposable test accounts/reset fixtures between phases (never reset O): a prior accepted
conversation must not be mistaken for a new-request eligibility check.

1. Signed-out requests to DM endpoints reject with 401; authenticated D sees
   messaging disabled and cannot enroll, query keys, sync, or send. A cannot
   query D's eligibility/keys, create a conversation with D, or act on an
   existing conversation ID involving D.
2. A and B on separate installs enroll each device. Compare identity
   fingerprints through an independent channel. Verify B's device cannot be
   substituted by a modified signed key bundle. Confirm every expected
   failure is explicit; no plaintext fallback.
3. Start with both public, no follows. A sends one synthetic message to B:
   B sees Requests, not Inbox; further sends before acceptance are denied;
   B accepts, then exchange messages from each device. Check display and
   ordering, notifications (no plaintext/preview), relaunch and network retry.
4. Reset pair fixture. Make B private, no approved followers. A cannot create
   a conversation, query recipient keys or send a message. A requests follow;
   pending approval does not grant DM access. B approves: A can send a single
   request, B can accept or decline. Reset; make mutual approved follows:
   A starts directly in Inbox without a request.
5. Block A from B; verify both sending directions fail, conversations no
   longer appear, and queued ciphertext is not delivered. Unblock does not
   resurrect the revoked conversation. Test declining and expiry separately.
6. Force offline/retry, app process death and duplicate message submission.
   Exactly one logical message survives. Inspect only synthetic server rows:
   bodies are opaque Olm envelopes, no copied story/media or text in database
   search/push/diagnostics.
7. Enable linking for test accounts. Sign in as A on third installation.
   A2 remains pending and cannot read/send DMs until both device users compare
   SAS and finish verified cross-signing; reject mismatched SAS and cancellation.
   Confirm A2 cannot replace master identity and revocation blocks A2
   immediately. Repeat with fresh A2 for verified history transfer.
8. Enable history transfer. Transfer A1 encrypted local synthetic history to
   verified A2. Compare message IDs/order/content locally. Interrupt during
   transfer, retry, duplicate acknowledge, and restart receiver; no double
   entries or plaintext. Unverified device and outsider cannot claim pages.
9. If story feature is enabled on staging, send a reply and mention through
   the encrypted DM composer. Check consent and recipient policy, then expire
   story; message stays, story preview/reference becomes unavailable without
   cached/downloaded copy, across both devices.
10. Confirm disallowed endpoints and old non-pilot conversation fixtures are
    absent from A/B lists, sync and ack scope. Disable pilot and verify all
    DM capabilities close for A/B/O/D; ordinary feed/profile still works.

## Reviewed production decision

Only enable production messaging after all applicable checks pass, dependency
and threat-model review is complete, device linking/history transfer are
tested against the actual SDK and persistent storage, and a security reviewer
signs off on privacy, metadata leakage, revocation, failure handling and
incident response. CI/fixture results do not prove actual device E2EE. Maintain
an emergency kill switch and keep the pilot allowlist disabled by default.
