"""Owner-scoped terminal creator uploads for the existing My uploads screen."""
from .creator_cloud_onboarding import _owner


def list_creator_publications(connection, owner, *, limit):
    owner = _owner(owner)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("invalid upload limit")
    with connection.cursor() as cur:
        cur.execute("""SELECT s.upload_id,p.content_id,COALESCE(c.title,'Rejected media'),
            COALESCE(c.mime_type,i.mime_type),s.size_bytes,p.state,s.created_at,p.created_at,p.failure_code,
            c.media_type,c.publication_state,c.rights_state,c.moderation_state,c.safety_state,
            c.availability_state,c.visibility,
            COALESCE((SELECT d.review_state FROM content_asset_rights_declaration d
                      WHERE d.content_id=c.content_id ORDER BY d.declaration_version DESC LIMIT 1),'not_submitted'),c.duration_ms,c.is_short
            FROM mobster_creator_upload_publication p
            JOIN mobster_creator_multipart_session s ON s.upload_id=p.upload_id
            JOIN mobster_creator_multipart_intent i ON i.upload_id=s.upload_id
            LEFT JOIN content_item c ON c.content_id=p.content_id AND c.creator_account_id=s.owner_account_id
            WHERE s.owner_account_id=%s AND c.deleted_at IS NULL AND (p.content_id IS NULL OR c.content_id IS NOT NULL)
            ORDER BY s.created_at DESC,s.upload_id DESC LIMIT %s""",(owner,limit))
        rows=cur.fetchall()
    return [{"uploadId":str(x[0]),"contentId":str(x[1]) if x[1] else None,"fileName":x[2],
             "mimeType":x[3],"sizeBytes":int(x[4]),"uploadState":"verified" if x[5]=="published" else "rejected",
             "createdAt":x[6].isoformat(),"finalizedAt":x[7].isoformat(),"failureCode":x[8],
             "mediaType":x[9],"publicationState":x[10],"rightsState":x[11],"moderationState":x[12],
             "safetyState":x[13],"availabilityState":x[14],"visibility":x[15],
             "rightsReviewState":x[16],"durationMs":int(x[17] or 0),
             "isShort":x[9]=="video" and bool(x[18]),"creatorCloud":True} for x in rows]


def merge_owner_uploads(platform, creator, limit):
    items=sorted(platform["items"]+creator,key=lambda item:(item.get("createdAt") or "",item["uploadId"]),
                 reverse=True)[:limit]
    return {"items":items,"count":len(items)}
