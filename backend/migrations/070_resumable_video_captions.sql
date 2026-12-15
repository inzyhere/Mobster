-- Checkpoint one bounded audio window at a time; never expose partial captions.
ALTER TABLE mobster_video_caption
    DROP CONSTRAINT mobster_video_caption_attempts_check,
    ADD CONSTRAINT mobster_caption_attempt_bound CHECK (attempts BETWEEN 0 AND 3),
    ADD COLUMN processed_ms integer NOT NULL DEFAULT 0 CHECK (processed_ms BETWEEN 0 AND 3600000),
    ADD COLUMN audio_duration_ms integer CHECK (audio_duration_ms BETWEEN 1 AND 3600000),
    ADD COLUMN partial_vtt text NOT NULL DEFAULT '' CHECK (octet_length(partial_vtt)<=262144),
    ADD COLUMN language_weights jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(language_weights)='object'),
    ADD CONSTRAINT mobster_caption_progress_bound CHECK (
        (audio_duration_ms IS NOT NULL AND processed_ms<=audio_duration_ms)
        OR (audio_duration_ms IS NULL AND processed_ms=0)
    );
-- Earlier unsupported rows represented the previous ten-minute extraction limit.
UPDATE mobster_video_caption SET state='pending',attempts=0,next_attempt_at=now()
    WHERE state='unsupported';
