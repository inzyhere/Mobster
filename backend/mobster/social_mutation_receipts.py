"""Opt-in receipts for explicit authenticated social mutations.

Uses the same migrated account receipt table and lock as library changes,
with disjoint request namespaces. Existing online clients remain unchanged.
No GIF/media delivery references or private message contents are retained
in receipt results.
"""
from __future__ import annotations

import json
import os

from .library_service import mutation_receipt_once


def enabled():
    return (os.getenv("MOBSTER_LIBRARY_OUTBOX_ENABLED", "false").lower() == "true"
            and os.getenv("MOBSTER_SOCIAL_OUTBOX_ENABLED", "false").lower() == "true")


def change_once(connection, account_id, route, payload, mutation_id, handler):
    if not isinstance(payload, dict):
        raise ValueError("explicit social mutation required")
    if route == "/me/follow":
        if set(payload) != {"targetId", "following"} or type(payload["following"]) is not bool:
            raise ValueError("explicit follow state required")
    elif route == "/community/likes":
        fields = set(payload)
        if fields == {"postId", "liked"}:
            if type(payload["liked"]) is not bool:
                raise ValueError("explicit liked state required")
        elif fields == {"postId", "reaction"}:
            if payload["reaction"] not in ("like", "dislike", "none"):
                raise ValueError("explicit reaction required")
        elif fields == {"postId", "notInterested"}:
            if type(payload["notInterested"]) is not bool:
                raise ValueError("explicit interest state required")
        else:
            raise ValueError("explicit social target required")
    elif route == "/community/comments":
        action = payload.get("action")
        if action == "create":
            if set(payload) - {"parentId", "replyToId"} != {"action", "postId", "commentId", "body"}:
                raise ValueError("durable comment receipts accept text-only submissions")
        elif action == "like":
            if type(payload.get("liked")) is not bool:
                raise ValueError("explicit liked state required")
        elif action != "remove":
            raise ValueError("explicit comment mutation required")
    else:
        raise ValueError("unsupported receipt route")

    def apply():
        result = handler(connection, account_id, payload)
        allowed = {"targetId", "following", "postId", "liked", "disliked", "likeCount",
                   "notInterested", "commentId", "state", "accepted",
                   "followerCount", "relationshipState"}
        if not isinstance(result, dict) or set(result) - allowed or len(json.dumps(result)) > 2048:
            raise ValueError("unsupported social receipt response")
        if any(isinstance(v, (dict, list)) for v in result.values()):
            raise ValueError("unsupported social receipt response")
        return result

    result, replayed = mutation_receipt_once(connection, account_id, "social:" + route, payload, mutation_id, apply)
    if replayed and route == "/me/follow":
        from .ephemeral_api import enabled as feature_enabled
        if feature_enabled("ACCOUNT_PRIVACY"):
            # A matching key confirms the original mutation was committed, not
            # that its historical relationship or count is still current.
            # Project the present pair in a single statement snapshot; never
            # replay an old count, resurrect a declined request, or reapply it.
            with connection.cursor() as cur:
                target = payload["targetId"]
                cur.execute("""SELECT mobster_audience(%s,%s,'followers'),
                    EXISTS(SELECT FROM mobster_follow_request r
                    JOIN fluxhub_account v ON v.account_id=r.requester_id AND v.account_status='active'
                    JOIN fluxhub_account a ON a.account_id=r.recipient_id AND a.account_status='active'
                    WHERE r.requester_id=%s AND r.recipient_id=%s
                    AND NOT EXISTS(SELECT FROM account_block b
                        WHERE (b.blocker_account_id,b.blocked_account_id)
                        IN ((r.requester_id,r.recipient_id),(r.recipient_id,r.requester_id))))""",
                            (account_id,target,account_id,target))
                following, pending = cur.fetchone()
            result = {"targetId": result["targetId"], "following": bool(following),
                      "receiptReplayed": True}
            if pending and not following:
                result["relationshipState"] = "requested"
    return result,replayed
