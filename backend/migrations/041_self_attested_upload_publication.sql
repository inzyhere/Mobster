-- Explicit self-attestation is not a human moderation decision.
ALTER TABLE content_asset_rights_declaration DROP CONSTRAINT content_asset_rights_declaration_check;
ALTER TABLE content_asset_rights_declaration DROP CONSTRAINT content_asset_rights_declaration_review_state_check;
ALTER TABLE content_asset_rights_declaration ADD CONSTRAINT content_asset_rights_declaration_check
    CHECK ((review_state IN ('pending','self_attested') AND reviewed_at IS NULL AND reviewer_account_id IS NULL)
        OR (review_state NOT IN ('pending','self_attested') AND reviewed_at IS NOT NULL AND reviewer_account_id IS NOT NULL));
ALTER TABLE content_asset_rights_declaration ADD CONSTRAINT content_asset_rights_declaration_review_state_check
    CHECK (review_state IN ('pending','self_attested','accepted','rejected','superseded'));
