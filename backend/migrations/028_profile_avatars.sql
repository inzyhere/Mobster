CREATE TABLE mobster_profile_avatar (
    account_id UUID PRIMARY KEY REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    asset_id UUID NOT NULL REFERENCES content_item(content_id) ON DELETE CASCADE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX mobster_profile_avatar_asset_idx ON mobster_profile_avatar(asset_id);
CREATE INDEX mobster_public_creator_assets_idx
    ON content_item(creator_account_id, published_at DESC, content_id DESC)
    WHERE source_type = 'catalogue_asset' AND publication_state = 'published'
      AND visibility = 'public' AND deleted_at IS NULL;
