-- New explicit public reactions only. Historical private library rows are not backfilled.
ALTER TABLE mobster_library_entry
    ADD COLUMN public_reaction_key TEXT,
    ADD CONSTRAINT mobster_public_reaction_key_check CHECK (
        public_reaction_key IS NULL OR
        (kind IN ('liked','disliked') AND char_length(public_reaction_key) BETWEEN 1 AND 512)
    );
-- One public like/dislike per viewer and canonical external identity.
CREATE UNIQUE INDEX mobster_public_reaction_once_idx
    ON mobster_library_entry(account_id, public_reaction_key)
    WHERE public_reaction_key IS NOT NULL;
CREATE INDEX mobster_public_like_count_idx
    ON mobster_library_entry(public_reaction_key, account_id)
    WHERE kind='liked' AND public_reaction_key IS NOT NULL;
