-- Private playlists; catalogue identities only, no signed URLs or provider tokens.
CREATE TABLE music_playlist (
    playlist_id UUID PRIMARY KEY,
    account_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 100),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX music_playlist_owner_idx ON music_playlist (account_id, updated_at DESC, playlist_id DESC);
CREATE TABLE music_playlist_track (
    playlist_id UUID NOT NULL REFERENCES music_playlist(playlist_id) ON DELETE CASCADE,
    content_id UUID NOT NULL REFERENCES content_item(content_id) ON DELETE CASCADE,
    added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (playlist_id, content_id)
);
CREATE INDEX music_playlist_track_page_idx ON music_playlist_track (playlist_id, added_at DESC, content_id DESC);
