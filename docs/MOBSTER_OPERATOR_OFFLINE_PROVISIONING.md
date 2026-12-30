# Offline operator enrollment and recovery (source-only, not activated)

Do not run against production until real PostgreSQL CI, signed private app,
domain/TLS/Digital Asset Links, authentication device tests, least-privilege
role grants and a recovery rehearsal are complete. No credentials are seeded
by migrations. Runtime cannot create/modify the singleton owner binding.

The CLI runs from the infrastructure custodian's secure interactive terminal,
never the public app, server route or CI. Supply the migration-owner connection
via its existing protected environment; never print a database URL or provider
key. Configure the independent exact operator RP, admin certificate origin and
separate TOTP keyring from the deployed secure secret store. Confirm Inzy's
immutable subject out of band, not by mutable username. Do not transfer
private keys, OTP seeds, tokens, backup data or database credentials through
chat or public repositories.

After all readiness gates, prepare the verified admin Android device key.
Compare its public device UUID/SPKI fingerprint physically. Retain an
owner-only local JSON file (0600) with the device public binding. The planned
registration ceremony consumes a public registration options bundle and
produces an exact WebAuthn credential response string signed by that device.
The client registration UI must be independently verified before real use.

From the backend directory on the verified owner computer, the offline module
is python -m mobster.operator_cli. The prepare operation requires the verified
account UUID, public device-binding file and new local bundle file. It requires
typing the action and UUID and confirming the displayed fingerprint. It
creates a five-minute registration challenge; copy only the public payload to
the verified device while retaining the untouched original owner-only file.
The complete operation requires that same UUID, retained bundle and owner-only
registration response file, plus non-sensitive change reference. All proofs
are checked, then a fresh authenticator setup URI is shown only on the local
TTY. Enter the current six-digit code in the non-echoing prompt. It installs
operator credentials disabled, records offline audit, and returns no token.
There is deliberately no enable operation in this source milestone.

For lost device, use the recovery-lock operation on the verified migration
owner computer with the same immutable UUID and a non-sensitive change
reference. It locks owner authority, advances the generation, invalidates
operator sessions, device credentials and operator factor, and preserves
ordinary consumer sessions/data. A new independently verified registration
is required. No email OTP or consumer passkey can recover operator authority.

The CLI checks local file ownership/mode, disallows symlinks and overwriting
the retained original, verifies distinct RP/origin and key custody, requires
an actual migration-owner login, and fails without printing exception details.
This is not a substitute for physical owner verification and protecting the
trusted terminal. Offline activation and actual device validation remain pending.

## Legacy reviewer cutover (not performed)

Migration131 introduces an empty, immutable retirement ledger protected by the
actual offline authority owner. All existing consumer reviewer lookups on
fluxhub_moderator share a DB-level RLS gate, including download-policy review
outside /moderation. Before cutover, existing legacy reviewer access continues.
After the verified owner records retirement, legacy reviewer rows become
invisible to restricted runtime accounts even after a recovery lock. Operator
activation also requires that exact immutable owner retirement marker. Ordinary
report submission, content ownership, creator download permission requests
and room-host controls are not disabled by this reviewer gate.

Do not retire until all equivalent scoped owner moderation/rights/live paths
and recovery rehearsal are actually verified. No retirement or enable command
is offered in this source milestone, and no retirement row has been inserted
in production. The retirement ledger is itself immutable evidence of the
offline decision; the DB infrastructure owner remains the ultimate custodian.
