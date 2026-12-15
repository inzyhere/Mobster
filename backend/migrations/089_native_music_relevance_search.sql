-- Native catalogue search only. The existing eligibility query owns admission.
-- No second search database or external provider modification.
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE FUNCTION mobster_music_search_tier(p_title text,p_artist text,p_query text,p_topic_match boolean)
RETURNS integer LANGUAGE sql STABLE PARALLEL SAFE AS $$
    WITH names AS (
        SELECT lower(regexp_replace(btrim(normalize(coalesce(p_title,''),NFKC)), '[[:space:]]+', ' ', 'g')) AS title,
               lower(regexp_replace(btrim(normalize(coalesce(p_artist,''),NFKC)), '[[:space:]]+', ' ', 'g')) AS artist,
               lower(regexp_replace(btrim(normalize(coalesce(p_query,''),NFKC)), '[[:space:]]+', ' ', 'g')) AS q
    )
    SELECT CASE
        WHEN q='' THEN 0
        WHEN title=q THEN 6
        WHEN artist=q THEN 5
        WHEN strpos(title,q)>0 THEN 4
        WHEN to_tsvector('simple',title) @@ plainto_tsquery('simple',q)
             OR strpos(artist,q)>0 THEN 3
        WHEN p_topic_match THEN 2
        -- Conservative whole-name typo recovery. Numeric queries remain exact
        -- intent; very short queries are too ambiguous for fuzzy admission.
        WHEN char_length(q)>=5 AND q !~ '[[:digit:]]'
             AND greatest(similarity(title,q),similarity(artist,q))>=0.50 THEN 1
        ELSE 0
    END FROM names;
$$;
