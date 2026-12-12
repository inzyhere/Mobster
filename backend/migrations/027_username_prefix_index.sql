CREATE INDEX fluxhub_account_username_prefix_idx ON fluxhub_account (username COLLATE "C") WHERE account_status = 'active';
