-- Stop direct grants before public accounts become private. Separate from
-- account mode so clients never see "private" until all prior grants expire.
CREATE TABLE mobster_private_media_transition (
 account_id uuid PRIMARY KEY REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
 drain_until timestamptz NOT NULL
);
