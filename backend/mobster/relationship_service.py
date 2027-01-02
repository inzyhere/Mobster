"""Native account follows, reusing the platform's existing social graph."""
from __future__ import annotations
import uuid
import re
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
        from .ephemeral_api import enabled
        if enabled("ACCOUNT_PRIVACY"):
            cur.execute("""SELECT account_id FROM fluxhub_account WHERE account_id IN (%s,%s)
                ORDER BY account_id FOR SHARE""",(owner,target))
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    ("mobster:relationship:" + ":".join(sorted((owner, target))),))
        from .account_privacy import requested
        if not following and enabled("ACCOUNT_PRIVACY"):
            requested(cur,owner,target,False)
        if not following:
            cur.execute("""DELETE FROM account_follow
                           WHERE follower_account_id = %s AND followed_account_id = %s""",
                        (owner, target))
            return _follow_result(cur, owner, target, False)
        cur.execute("""SELECT 1 FROM fluxhub_account a
                       WHERE a.account_id = %s AND a.account_status = 'active'
                         AND NOT EXISTS (SELECT 1 FROM account_block b
                           WHERE (b.blocker_account_id = %s AND b.blocked_account_id = a.account_id)
                              OR (b.blocked_account_id = %s AND b.blocker_account_id = a.account_id))""",
                    (target, owner, owner))
        if not cur.fetchone():
            raise ValueError("account unavailable")
        if enabled("ACCOUNT_PRIVACY") and requested(cur,owner,target,True):
            return {"targetId":target,"following":False,"relationshipState":"requested"}
        cur.execute("""INSERT INTO account_follow (follower_account_id, followed_account_id)
                       VALUES (%s, %s) ON CONFLICT DO NOTHING
                       RETURNING follower_account_id""", (owner, target))
        created = cur.fetchone() is not None
    if created:
        # A failure in notification creation rolls back the follow too.
        emit_new_follower(connection, target, owner)
    with connection.cursor() as cur:
        return _follow_result(cur, owner, target, True)


def _id(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("invalid account ID") from None


def set_block(connection, account_id, payload):
    if not isinstance(payload, dict) or set(payload) != {"targetId", "blocked"}:
        raise ValueError("targetId and blocked required")
    if type(payload["blocked"]) is not bool:
        raise ValueError("blocked must be boolean")
    owner, target = _id(account_id), _id(payload["targetId"])
    if owner == target:
        raise ValueError("cannot block yourself")
    with connection.cursor() as cur:
        from .ephemeral_api import enabled
        if enabled("ACCOUNT_PRIVACY"):
            cur.execute("""SELECT account_id FROM fluxhub_account WHERE account_id IN (%s,%s)
                ORDER BY account_id FOR SHARE""",(owner,target))
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    ("mobster:relationship:" + ":".join(sorted((owner, target))),))
        if payload["blocked"]:
            cur.execute("SELECT 1 FROM fluxhub_account WHERE account_id = %s AND account_status = 'active'", (target,))
            if not cur.fetchone():
                raise ValueError("account unavailable")
            cur.execute("""INSERT INTO account_block (blocker_account_id, blocked_account_id)
                           VALUES (%s, %s) ON CONFLICT DO NOTHING""", (owner, target))
            cur.execute("""DELETE FROM account_follow
                           WHERE (follower_account_id = %s AND followed_account_id = %s)
                              OR (follower_account_id = %s AND followed_account_id = %s)""",
                        (owner, target, target, owner))
            if enabled("ACCOUNT_PRIVACY"):
                from .account_privacy import clear_request
                clear_request(cur,owner,target)
                clear_request(cur,target,owner)
        else:
            cur.execute("""DELETE FROM account_block
                           WHERE blocker_account_id = %s AND blocked_account_id = %s""", (owner, target))
    return {"targetId": target, "blocked": payload["blocked"]}


def _visible(cur, owner, target):
    cur.execute("""SELECT a.account_id, a.username, a.display_name, a.bio,
                      EXISTS (SELECT 1 FROM account_follow f
                              WHERE f.follower_account_id = %s AND f.followed_account_id = a.account_id)
                   FROM fluxhub_account a WHERE a.account_id = %s AND a.account_status = 'active'
                     AND NOT EXISTS (SELECT 1 FROM account_block b
                         WHERE (b.blocker_account_id = %s AND b.blocked_account_id = a.account_id)
                            OR (b.blocked_account_id = %s AND b.blocker_account_id = a.account_id))""",
                (owner, target, owner, owner))
    row = cur.fetchone()
    if not row:
        raise ValueError("account unavailable")
    return row


_PUBLIC_RELATION_FILTER = """ AND NOT EXISTS (SELECT 1 FROM account_block b
                        WHERE (b.blocker_account_id = %s AND b.blocked_account_id = a.account_id)
                           OR (b.blocked_account_id = %s AND b.blocker_account_id = a.account_id))
                        AND NOT EXISTS (SELECT 1 FROM account_block b
                        WHERE (b.blocker_account_id = %s AND b.blocked_account_id = a.account_id)
                           OR (b.blocked_account_id = %s AND b.blocker_account_id = a.account_id))"""


def _follow_result(cur, owner, target, following):
    # Match public-profile/list visibility; never reveal a count through a
    # mutation result when an unapproved visitor cannot view the profile.
    from .ephemeral_api import enabled
    if enabled("ACCOUNT_PRIVACY"):
        cur.execute("SELECT mobster_audience(%s,%s,'signed_in')",(owner,target))
        if not cur.fetchone()[0]:
            return {"targetId":target,"following":following}
    cur.execute("SELECT (SELECT count(*) FROM account_follow r "
                "JOIN fluxhub_account a ON a.account_id = r.follower_account_id "
                "WHERE r.followed_account_id = %s AND a.account_status = 'active'" +
                _PUBLIC_RELATION_FILTER + ") "
                "FROM fluxhub_account target WHERE target.account_id=%s AND target.account_status='active' "
                "AND NOT EXISTS (SELECT 1 FROM account_block b "
                "WHERE (b.blocker_account_id=%s AND b.blocked_account_id=target.account_id) "
                "OR (b.blocked_account_id=%s AND b.blocker_account_id=target.account_id))",
                (target, owner, owner, target, target, target, owner, owner))
    count = cur.fetchone()
    result = {"targetId": target, "following": following}
    if count is not None:
        result["followerCount"] = int(count[0])
    return result


def public_profile(connection, account_id, target_id):
    owner, target = _id(account_id), _id(target_id)
    with connection.cursor() as cur:
        row = _visible(cur, owner, target)
        from .ephemeral_api import enabled
        if enabled("ACCOUNT_PRIVACY"):
            cur.execute("""SELECT mobster_audience(%s,%s,'signed_in'),
             EXISTS(SELECT FROM mobster_follow_request WHERE requester_id=%s AND recipient_id=%s)""",
             (owner,target,owner,target))
            accessible,pending=cur.fetchone()
            if not accessible:
                username="" if row[1].startswith("m_") else row[1]
                from .creator_assets import avatar_id
                # Public aggregate relationship counts are profile metadata;
                # list membership and protected media still require approval.
                summary={}
                for label, anchor, member in (
                    ("followerCount", "followed_account_id", "follower_account_id"),
                    ("followingCount", "follower_account_id", "followed_account_id"),
                ):
                    cur.execute("SELECT count(*) FROM account_follow r JOIN fluxhub_account a ON a.account_id=r." +
                        member + " WHERE r." + anchor + "=%s AND a.account_status='active'" +
                        _PUBLIC_RELATION_FILTER, (target,owner,owner,target,target))
                    summary[label]=int(cur.fetchone()[0])
                return {"accountId":target,"username":username,"displayName":row[2] or username or "Mobster member",
                    "avatarAssetId":avatar_id(connection,target),"private":True,"canViewContent":False,"following":False,
                    "relationshipState":"requested" if pending else "none",
                    "publishedCount":None,"bio":row[3] or "",**summary}
            from .account_privacy import privacy
            counts = {"private":privacy(cur,target)["accountMode"]=="private","canViewContent":True}
        else:
            counts = {}
        for label, anchor, member in (
            ("followerCount", "followed_account_id", "follower_account_id"),
            ("followingCount", "follower_account_id", "followed_account_id"),
        ):
            cur.execute("SELECT count(*) FROM account_follow r "
                        "JOIN fluxhub_account a ON a.account_id = r." + member +
                        " WHERE r." + anchor + " = %s AND a.account_status = 'active'" +
                        _PUBLIC_RELATION_FILTER, (target, owner, owner, target, target))
            counts[label] = int(cur.fetchone()[0])
        from .profile_media import PROFILE_PUBLIC_COUNT_SQL, profile_public_params
        cur.execute(PROFILE_PUBLIC_COUNT_SQL, profile_public_params(owner,target))
        counts["publishedCount"] = int(cur.fetchone()[0])
        from .story_service import available as story_available, ACTIVE as STORY_ACTIVE
        if story_available(cur):
            cur.execute("SELECT EXISTS(SELECT 1"+STORY_ACTIVE+" AND b.owner_id=%s)",(owner,target))
            counts["activeStory"]=bool(cur.fetchone()[0])
    from .creator_assets import avatar_id
    username = "" if row[1].startswith("m_") else row[1]
    return {"accountId": str(row[0]), "username": username,
            "avatarAssetId": avatar_id(connection, target),
            "displayName": row[2] or username or "Mobster member",
            "bio": row[3] or "", "following": bool(row[4]), **counts}


def list_relationships(connection, account_id, target_id, kind, *, limit=30, cursor=None):
    owner, target = _id(account_id), _id(target_id)
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    if kind not in ("followers", "following", "blocked"):
        raise ValueError("invalid relationship list")
    if kind == "blocked" and owner != target:
        raise PermissionError("blocked accounts are private")
    tables = {
        "followers": ("account_follow", "followed_account_id", "follower_account_id"),
        "following": ("account_follow", "follower_account_id", "followed_account_id"),
        "blocked": ("account_block", "blocker_account_id", "blocked_account_id"),
    }
    table, anchor, member = tables[kind]
    params = [target]
    filters = ""
    if kind != "blocked":
        filters += _PUBLIC_RELATION_FILTER
        params.extend([owner, owner, target, target])
    if cursor is not None:
        filters += " AND a.account_id > %s"
        params.append(_id(cursor))
    with connection.cursor() as cur:
        if kind != "blocked":
            _visible(cur, owner, target)
        from .ephemeral_api import enabled
        if enabled("ACCOUNT_PRIVACY"):
            cur.execute("SELECT mobster_audience(%s,%s,'signed_in')",(owner,target))
            if not cur.fetchone()[0]:
                raise ValueError("account unavailable")
        cur.execute("SELECT a.account_id, a.username, a.display_name FROM " + table +
                    " r JOIN fluxhub_account a ON a.account_id = r." + member +
                    " WHERE r." + anchor + " = %s" +
                    ("" if kind == "blocked" else " AND a.account_status = 'active'") +
                    filters + " ORDER BY a.account_id LIMIT %s", params + [limit + 1])
        rows = cur.fetchall()
    items = []
    for row in rows[:limit]:
        username = "" if row[1].startswith("m_") else row[1]
        items.append({"accountId": str(row[0]), "username": username,
                      "displayName": row[2] or username or "Mobster member"})
    return {"items": items, "nextCursor": items[-1]["accountId"] if len(rows) > limit else None}


def search_accounts(connection, account_id, payload):
    """Bounded claimed-username prefix search, never private contact discovery."""
    owner = _id(account_id)
    if not isinstance(payload, dict) or set(payload) != {"query"}:
        raise ValueError("query required")
    query = payload["query"]
    if not isinstance(query, str):
        raise ValueError("invalid username query")
    query = query.strip().removeprefix("@").lower()
    if not re.fullmatch(r"[a-z0-9_]{3,32}", query) or query.startswith("m_"):
        raise ValueError("enter at least three username characters")
    # A C-collation prefix range treats underscores literally and can use
    # the matching ordered index without wildcard interpolation.
    upper = query[:-1] + chr(ord(query[-1]) + 1)
    with connection.cursor() as cur:
        cur.execute("""SELECT a.account_id, a.username, a.display_name
                       FROM fluxhub_account a
                       WHERE a.username COLLATE "C" >= %s
                         AND a.username COLLATE "C" < %s
                         AND left(a.username, 2) <> 'm_'
                         AND a.account_status = 'active'
                         AND NOT EXISTS (SELECT 1 FROM account_block b
                             WHERE (b.blocker_account_id = %s AND b.blocked_account_id = a.account_id)
                                OR (b.blocked_account_id = %s AND b.blocker_account_id = a.account_id))
                       ORDER BY a.username COLLATE "C" LIMIT 30""",
                    (query, upper, owner, owner))
        rows = cur.fetchall()
    return {"items": [{"accountId": str(r[0]), "username": r[1],
                       "displayName": r[2] or r[1]} for r in rows]}
