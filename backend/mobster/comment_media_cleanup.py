"""Bounded garbage collection of detached comment-only objects.

Never enumerate buckets or delete catalogue assets. A failed remote operation
retains its quota reservation. Use the same lock as gallery submission.
"""
import re
import uuid


def cleanup_comment_media(connection, storage, *, limit=10):
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("cleanup limit must be 1 to 50")
    if getattr(storage,"PROVIDER",None) != "neon_object_storage" or not callable(getattr(storage,"delete_object",None)):
        raise ValueError("configured comment storage is required")
    cleaned, skipped = 0, 0
    with connection.cursor() as cur:
        cur.execute("""SELECT media_id FROM mobster_comment_media m
            WHERE touched_at < clock_timestamp() - interval '24 hours'
              AND NOT EXISTS (SELECT 1 FROM mobster_post_comment c
                              WHERE c.gallery_attachment_id=m.media_id)
            ORDER BY touched_at,media_id LIMIT %s""", (limit,))
        ids = [str(row[0]) for row in cur.fetchall()]
    connection.commit()
    for identifier in ids:
        try:
            with connection.cursor() as cur:
                cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))",
                            ("mobster:comment-media:" + identifier,))
                if not cur.fetchone()[0]:
                    skipped += 1
                    connection.rollback()
                    continue
                cur.execute("""SELECT author_id::text,normalized_sha256,storage_key
                    FROM mobster_comment_media m WHERE media_id=%s
                      AND touched_at < clock_timestamp()-interval '24 hours'
                      AND NOT EXISTS (SELECT 1 FROM mobster_post_comment c
                                      WHERE c.gallery_attachment_id=m.media_id)
                    FOR UPDATE OF m""", (identifier,))
                row = cur.fetchone()
                if not row:
                    skipped += 1
                    connection.rollback()
                    continue
                author,digest,key = row
                expected = "private/mobster/comment-media/" + str(uuid.UUID(author)) + "/" + str(uuid.UUID(identifier)) + "/" + digest
                if not re.fullmatch(r"[0-9a-f]{64}",digest) or key != expected:
                    skipped += 1
                    connection.rollback()
                    continue
                storage.delete_object(key)
                cur.execute("DELETE FROM mobster_comment_media WHERE media_id=%s", (identifier,))
                if cur.rowcount != 1:
                    raise RuntimeError("comment reservation changed")
            connection.commit()
            cleaned += 1
        except Exception:
            connection.rollback()
            raise
    return {"cleaned":cleaned,"skipped":skipped}
