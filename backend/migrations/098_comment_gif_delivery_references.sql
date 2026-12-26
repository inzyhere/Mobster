-- Preserve the exact provider-returned URLs as references, never media copies.
-- Existing comments remain valid with a NULL delivery reference.
ALTER TABLE mobster_post_comment ADD COLUMN external_gif_delivery jsonb;
ALTER TABLE mobster_post_comment ADD CONSTRAINT mobster_comment_gif_delivery_valid CHECK (
    external_gif_delivery IS NULL OR (
        external_gif_provider = 'klipy' AND external_gif_key IS NOT NULL AND state <> 'removed'
        AND jsonb_typeof(external_gif_delivery) = 'object'
        AND external_gif_delivery ?& ARRAY['url','previewUrl','title','attribution']
        AND external_gif_delivery - ARRAY['url','previewUrl','title','attribution'] = '{}'::jsonb
        AND jsonb_typeof(external_gif_delivery->'url') = 'string'
        AND jsonb_typeof(external_gif_delivery->'previewUrl') = 'string'
        AND jsonb_typeof(external_gif_delivery->'title') = 'string'
        AND jsonb_typeof(external_gif_delivery->'attribution') = 'string'
        AND octet_length(external_gif_delivery::text) <= 10000
    )
);
