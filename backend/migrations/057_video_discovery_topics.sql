-- Coarse public-topic coverage signals, not personal search history.
-- One bounded row per reviewed topic; no account, query text, IP or event log.
CREATE TABLE mobster_video_discovery_topic (
    topic TEXT PRIMARY KEY CHECK (topic IN (
        'music','cricket','football','science','mathematics','astronomy',
        'documentary','animation','story','shayari','comedy','song',
        'recipe','tutorial','dance','history')),
    day DATE NOT NULL,
    gap_count INTEGER NOT NULL CHECK (gap_count BETWEEN 1 AND 1000)
);
