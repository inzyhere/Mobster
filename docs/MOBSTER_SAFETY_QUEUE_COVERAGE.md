# Administration: honest safety coverage

The existing operator public native case surface reviews reported native
public content, public text/comments and eligible public native media.
Its bounded overview counts pending content reports globally, including
some reports the case reviewer cannot open. This change separates three
aggregate-only indicators so that coverage limits cannot masquerade as an
empty queue:

- Pending reports of Mobster-owned comments on external discussions:
  the external video's bytes and publisher are not accessed.
- Retained story reports: the current story schema has no adjudication
  state, so the number is retained reports, not pending decisions.
- Pending live chat messages, independent of user-submitted live chat reports.

Each metric is bounded to 1,001 matching rows with the existing strict one
second query timeout, same signed operator admission and audit. No actor,
reporter, target ID, body, external link, expired content, private chat or
media is returned. No data is retained or fetched by this feature.
Unavailable tables/queries are unknown, not a zero.

These are visibility/triage indicators, **not** complete review workflows.
The dedicated review paths for reported external comments, active public
live chat and story reports require their own authorization, expiry and
evidence rules, explicit adjudication, then device tests. Never recover
an expired live stream/story or disclose DM plaintext. Private report
review requires explicit reporter-supplied evidence and additional privacy
design. A platform-wide "all cases resolved" claim is not justified.
