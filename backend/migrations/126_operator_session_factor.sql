-- 125 has never issued a session. Bind future operator families to the exact
-- active operator factor, so offline replacement or removal cannot retain them.
ALTER TABLE mobster_operator_session ADD COLUMN factor_id uuid NOT NULL
    REFERENCES mobster_auth_factor(factor_id) ON DELETE CASCADE;
