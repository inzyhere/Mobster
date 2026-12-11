"""Role discovery and read-only safety status for native moderation."""
from .notification_service import _id
from .comment_service import _moderator


def review_access(connection, account_id):
    with connection.cursor() as cur:
        cur.execute("""SELECT can_review_content, can_review_rights
            FROM fluxhub_moderator WHERE account_id = %s AND active = TRUE""", (_id(account_id),))
        row = cur.fetchone()
    return {"content": bool(row and row[0]), "rights": bool(row and row[1])}


def safety_queue(connection, account_id, *, limit=25):
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    reviewer = _id(account_id)
    with connection.cursor() as cur:
        _moderator(cur, reviewer)
        cur.execute("""SELECT content_id, title, media_type, safety_state,
            availability_state, created_at FROM content_item
            WHERE source_type = 'catalogue_asset' AND deleted_at IS NULL
              AND publication_state = 'draft'
              AND safety_state IN ('pending','failed','quarantined','stale')
            ORDER BY created_at, content_id LIMIT %s""", (limit,))
        rows = cur.fetchall()
    return {"items": [{"contentId": str(r[0]), "title": r[1], "mediaType": r[2],
        "safetyState": r[3], "availabilityState": r[4],
        "createdAt": r[5].isoformat()} for r in rows]}
