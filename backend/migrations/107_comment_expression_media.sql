-- Extend original provider references with an optional explicit media kind.
-- Existing GIF references and comments remain unchanged. Clips carry an exact
-- provider preview URL plus an exact provider video URL; we never store media bytes.
ALTER TABLE mobster_post_comment
    DROP CONSTRAINT mobster_comment_gif_delivery_valid,
    ADD CONSTRAINT mobster_comment_gif_delivery_valid CHECK (
        external_gif_delivery IS NULL OR (
            external_gif_provider = 'klipy' AND external_gif_key IS NOT NULL AND state <> 'removed'
            AND jsonb_typeof(external_gif_delivery) = 'object'
            AND external_gif_delivery ?& ARRAY['url','previewUrl','title','attribution']
            AND external_gif_delivery - ARRAY['url','previewUrl','title','attribution','kind','clipUrl'] = '{}'::jsonb
            AND jsonb_typeof(external_gif_delivery->'url') = 'string'
            AND jsonb_typeof(external_gif_delivery->'previewUrl') = 'string'
            AND jsonb_typeof(external_gif_delivery->'title') = 'string'
            AND jsonb_typeof(external_gif_delivery->'attribution') = 'string'
            AND (NOT (external_gif_delivery ? 'kind') OR (
                jsonb_typeof(external_gif_delivery->'kind') = 'string'
                AND external_gif_delivery->>'kind' IN ('gif','sticker','clip','static-meme')
            ))
            AND (CASE WHEN external_gif_delivery->>'kind' = 'clip' THEN
                external_gif_delivery ? 'clipUrl' AND jsonb_typeof(external_gif_delivery->'clipUrl') = 'string'
                ELSE NOT (external_gif_delivery ? 'clipUrl') END)
            AND octet_length(external_gif_delivery::text) <= 10000
        )
    );
