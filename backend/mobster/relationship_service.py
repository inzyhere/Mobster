"""Native account follows, reusing the platform's existing social graph."""
from __future__ import annotations
import uuid
from .notification_service import emit_new_follower


def set_follow(connection, account_id, payload):
    if not isinstance(payload, dict) or set(payload) != {"targetId", "following"}:
        raise ValueError("targetId and following required")
    if type(payload["following"]) is not bool:
        raise ValueError("following must be a boolean")
    try:
        owner = str(uuid.UUID(str(account_id)))
        target = str(uuid.UUID(str(payload["targetId"])))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("invalid account ID") from None
    if owner == target:
        raise ValueError("cannot follow yourself")
    following = payload["following"]
    with connection.cursor() as cur:
        # Serialize relationship changes on an unordered account pair. Future
        # native block/unblock writers must acquire this same lock.
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    ("mobster:relationship:" + ":".join(sorted((owner, target))),))
        if not following:
            cur.execute("""DELETE FROM account_follow
                           WHERE follower_account_id = %s AND followed_account_id = %s""",
                        (owner, target))
            return {"targetId": target, "following": False}
        cur.execute("""SELECT 1 FROM fluxhub_account a
                       WHERE a.account_id = %s AND a.account_status = 'active'
                         AND NOT EXISTS (SELECT 1 FROM account_block b
                           WHERE (b.blocker_account_id = %s AND b.blocked_account_id = a.account_id)
                              OR (b.blocked_account_id = %s AND b.blocker_account_id = a.account_id))""",
                    (target, owner, owner))
        if not cur.fetchone():
            raise ValueError("account unavailable")
        cur.execute("""INSERT INTO account_follow (follower_account_id, followed_account_id)
                       VALUES (%s, %s) ON CONFLICT DO NOTHING
                       RETURNING follower_account_id""", (owner, target))
        created = cur.fetchone() is not None
    if created:
        # A failure in notification creation rolls back the follow too.
        emit_new_follower(connection, target, owner)
    return {"targetId": target, "following": True}
