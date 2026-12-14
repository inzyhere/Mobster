-- CJK titles may have no word boundaries. Character intersection is a
-- candidate filter, never a substitute for contiguous substring validation.
CREATE INDEX mobster_primary_video_cjk_char_idx
  ON mobster_video_search_document
  USING GIN (regexp_split_to_array(normalize(title,NFKC),''))
  WHERE admission_kind='primary_watch';
