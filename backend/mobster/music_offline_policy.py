"""Explicit, independently reviewed native music offline distribution policy."""
import os
import uuid
from .feed_repository import ModeratorAccessDenied


def listener_downloads_enabled():
    return os.environ.get("MOBSTER_LISTENER_DOWNLOADS_ENABLED", "").lower() == "true"


# Correlate with the already eligible content/upload rows in the media adapter.
# A newer declaration, changed bytes or withdrawn approval invalidates access.
LISTENER_CONDITION = """
 EXISTS (
    SELECT 1 FROM music_offline_permission p
    JOIN content_asset_rights_declaration d ON d.declaration_id = p.rights_declaration_id
    WHERE p.content_id = c.content_id AND p.creator_account_id = c.creator_account_id
      AND p.state = 'approved' AND p.object_sha256 = u.verified_sha256
      AND d.content_id = c.content_id AND d.creator_account_id = c.creator_account_id
      AND d.review_state = 'accepted'
      AND NOT EXISTS (SELECT 1 FROM content_asset_rights_declaration newer
          WHERE newer.content_id = c.content_id AND newer.declaration_version > d.declaration_version)
 )
"""


def change_permission(connection, account_id, content_id, payload):
    actor = str(uuid.UUID(str(account_id)))
    asset = str(uuid.UUID(str(content_id)))
    if not isinstance(payload, dict):
        raise ValueError("invalid download policy")
    action = payload.get("action")
    if not isinstance(action,str):
        raise ValueError("invalid download policy action")
    expected = {"action", "permissionId", "evidence", "attested"} if action == "request" else (
        {"action", "permissionId", "reviewNote"} if action in {"approve", "reject"} else {"action", "permissionId"})
    if action not in {"request", "approve", "reject", "revoke"} or set(payload) != expected:
        raise ValueError("invalid download policy action")
    permission = str(uuid.UUID(str(payload["permissionId"])))
    with connection.cursor() as cur:
        # Lock per asset before reading or mutating policy, including concurrent retries.
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("music-offline:" + asset,))
        cur.execute("""SELECT creator_account_id FROM content_item
            WHERE content_id=%s AND source_type='catalogue_asset' AND media_type='audio'""", (asset,))
        row = cur.fetchone()
        if not row:
            raise ValueError("native audio not found")
        creator = str(row[0])
        if action == "request":
            if actor != creator:
                raise PermissionError("only the uploader can request listener downloads")
            evidence = payload["evidence"]
            if payload["attested"] is not True or not isinstance(evidence, str) or not 1 <= len(evidence.strip()) <= 2000:
                raise ValueError("explicit offline distribution attestation and evidence required")
            evidence = evidence.strip()
            cur.execute("""SELECT state, evidence FROM music_offline_permission
                WHERE permission_id=%s AND content_id=%s AND creator_account_id=%s""",
                (permission, asset, actor))
            prior = cur.fetchone()
            if prior:
                if prior[1] != evidence:
                    raise ValueError("permission ID already used for different evidence")
                return {"permissionId": permission, "contentId": asset, "state": prior[0]}
            cur.execute("""SELECT 1 FROM music_offline_permission
                WHERE content_id=%s AND state IN ('pending','approved')""", (asset,))
            if cur.fetchone():
                raise ValueError("revoke existing permission before requesting another")
            cur.execute("""INSERT INTO music_offline_permission
                (permission_id,content_id,creator_account_id,rights_declaration_id,object_sha256,evidence)
                SELECT %s,c.content_id,c.creator_account_id,d.declaration_id,u.verified_sha256,%s
                FROM content_item c JOIN fluxhub_upload_session u ON u.content_id=c.content_id
                JOIN content_asset_rights_declaration d ON d.content_id=c.content_id
                    AND d.creator_account_id=c.creator_account_id
                WHERE c.content_id=%s AND c.creator_account_id=%s
                  AND c.source_type='catalogue_asset' AND c.media_type='audio'
                  AND c.publication_state='published' AND c.visibility='public'
                  AND c.rights_state='cleared' AND c.moderation_state='approved'
                  AND c.safety_state='clean' AND c.availability_state='available' AND c.deleted_at IS NULL
                  AND u.state='verified' AND u.creator_account_id=c.creator_account_id
                  AND u.verified_sha256 IS NOT NULL AND d.review_state='accepted'
                  AND NOT EXISTS (SELECT 1 FROM content_asset_rights_declaration newer
                    WHERE newer.content_id=c.content_id AND newer.declaration_version>d.declaration_version)
                RETURNING permission_id""", (permission, evidence, asset, actor))
            if not cur.fetchone():
                raise ValueError("eligible reviewed published audio required")
            state = "pending"
        else:
            if action != "revoke" or actor != creator:
                cur.execute("""SELECT 1 FROM fluxhub_moderator m JOIN fluxhub_account a ON a.account_id=m.account_id
                    WHERE m.account_id=%s AND m.active AND m.can_review_rights AND a.account_status='active'""", (actor,))
                if not cur.fetchone():
                    raise ModeratorAccessDenied("rights reviewer required")
            if action in {"approve", "reject"}:
                if actor == creator:
                    raise ModeratorAccessDenied("uploaders cannot approve their own permission")
                note = payload["reviewNote"]
                if not isinstance(note, str) or not 1 <= len(note.strip()) <= 2000:
                    raise ValueError("explicit review note required")
                state = "approved" if action == "approve" else "rejected"
                cur.execute("""UPDATE music_offline_permission SET state=%s, reviewer_id=%s,
                    reviewed_at=now(), review_note=%s WHERE permission_id=%s AND content_id=%s
                    AND state='pending' RETURNING permission_id""", (state, actor, note.strip(), permission, asset))
            else:
                state = "revoked"
                cur.execute("""UPDATE music_offline_permission SET state='revoked', revoked_at=now(), revoked_by=%s
                    WHERE permission_id=%s AND content_id=%s AND state IN ('pending','approved')
                    RETURNING permission_id""", (actor, permission, asset))
            if not cur.fetchone():
                raise ValueError("permission no longer in the required state")
    return {"permissionId": permission, "contentId": asset, "state": state}


def pending_permissions(connection, reviewer_id):
    with connection.cursor() as cur:
        cur.execute("""SELECT 1 FROM fluxhub_moderator m JOIN fluxhub_account a ON a.account_id=m.account_id
            WHERE m.account_id=%s AND m.active AND m.can_review_rights AND a.account_status='active'""", (reviewer_id,))
        if not cur.fetchone():
            raise ModeratorAccessDenied("rights reviewer required")
        cur.execute("""SELECT p.permission_id,p.content_id,p.creator_account_id,p.evidence,c.title,p.object_sha256
            FROM music_offline_permission p JOIN content_item c ON c.content_id=p.content_id
            WHERE p.state='pending' AND p.creator_account_id<>%s
            ORDER BY p.requested_at,p.permission_id LIMIT 50""", (reviewer_id,))
        rows = cur.fetchall()
    return {"items": [{"permissionId":str(r[0]),"contentId":str(r[1]),"creatorId":str(r[2]),
        "evidence":r[3],"title":r[4],"sha256":r[5]} for r in rows]}


def owner_permission(connection, account_id, content_id):
    """Read current request state only for the active uploader."""
    actor = str(uuid.UUID(str(account_id)))
    asset = str(uuid.UUID(str(content_id)))
    with connection.cursor() as cur:
        cur.execute("""SELECT 1 FROM content_item c
            JOIN fluxhub_account a ON a.account_id=c.creator_account_id AND a.account_status='active'
            WHERE c.content_id=%s AND c.creator_account_id=%s
              AND c.source_type='catalogue_asset' AND c.media_type='audio'""", (asset, actor))
        if not cur.fetchone():
            raise PermissionError("owned native audio required")
        cur.execute("""SELECT permission_id,state,review_note FROM music_offline_permission
            WHERE content_id=%s AND creator_account_id=%s
            ORDER BY (state IN ('pending','approved')) DESC,requested_at DESC,permission_id DESC LIMIT 1""",
            (asset, actor))
        row = cur.fetchone()
    return {"contentId":asset,"permissionId":str(row[0]) if row else None,
            "state":row[1] if row else "not_requested","reviewNote":row[2] if row else ""}
