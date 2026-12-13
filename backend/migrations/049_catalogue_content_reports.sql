-- Public catalogue media use the same report and independent review queue.
ALTER TABLE mobster_content_report DROP CONSTRAINT mobster_content_report_post_id_fkey;
ALTER TABLE mobster_content_report ADD CONSTRAINT mobster_content_report_post_id_fkey
    FOREIGN KEY (post_id) REFERENCES content_item(content_id) ON DELETE CASCADE;
