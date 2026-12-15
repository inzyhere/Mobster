"""Viewer-filtered snapshots on the shared realtime connection.

Scope wakeups are hints, never data. Pulse is sampled on a fixed cadence
rather than broadcasting individual participation changes.
"""
import hashlib
import json
import os
from .native_live_control import identifier, enabled as live_enabled, LiveNotFound, LiveConflict
from .native_live_chat import LiveChat, enabled as chat_enabled
from .native_pulse import NativePulse, enabled as pulse_enabled
from .comment_service import list_comments
from .realtime_events import account_uuid

PERIODS={"discussion":20.0,"chat":10.0,"pulse":5.0}


def enabled():
    return os.getenv("MOBSTER_REALTIME_SCOPES_ENABLED","false").lower()=="true"


def parse_scopes(value):
    if not isinstance(value,list) or len(value)>2:
        raise ValueError("invalid scopes")
    result=[]
    for item in value:
        if not isinstance(item,dict) or set(item) not in ({"kind","id"},{"kind","id","parentId"}):
            raise ValueError("invalid scope")
        kind=item["kind"]
        if not isinstance(kind,str) or kind not in PERIODS:
            raise ValueError("invalid scope kind")
        target=identifier(item["id"])
        parent=item.get("parentId")
        if "parentId" in item:
            if kind!="discussion":
                raise ValueError("invalid parent")
            parent=identifier(parent)
        result.append((kind,target,parent))
    if len(set(result))!=len(result):
        raise ValueError("duplicate scope")
    if len(result)==2 and (set(s[0] for s in result)!={"chat","pulse"} or result[0][1]!=result[1][1]):
        raise ValueError("only one active view may subscribe")
    return result


def scope_key(scope):
    return scope[0]+":"+scope[1]


def public_scope(scope):
    kind,target,parent=scope
    result={"kind":kind,"id":target}
    if parent is not None:
        result["parentId"]=parent
    return result


def revision(snapshot):
    raw=json.dumps(snapshot,sort_keys=True,separators=(",",":"),ensure_ascii=True)
    if len(raw.encode())>262144:
        raise ValueError("scope snapshot exceeds transport budget")
    return hashlib.sha256(raw.encode()).hexdigest()


def discussion_snapshot(db,owner,target,parent):
    result=list_comments(db,owner,target,limit=20,parent_id=parent)
    with db.cursor() as cur:
        # Match viewer visibility, not a raw global counter. Dislikes and
        # recommendation preferences never appear in the audience snapshot.
        cur.execute("""SELECT count(*) FROM feed_item_feedback f
            JOIN fluxhub_account a ON a.account_id=f.account_id AND a.account_status='active'
            WHERE f.content_id=%s AND f.feedback_type='like' AND f.is_active
              AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
                (b.blocker_account_id=%s AND b.blocked_account_id=f.account_id)
                OR (b.blocked_account_id=%s AND b.blocker_account_id=f.account_id))""",
            (target,owner,owner))
        result["likeCount"]=int(cur.fetchone()[0])
    return result


def authorized_scope(connect,digest,owner,scope):
    """Authorize the native session again and run the same REST visibility gates.

    Existing visibility helpers use FOR SHARE, so use a normal transaction
    with bounded statement and lock timeouts, and always roll it back.
    """
    db=connect()
    try:
        with db.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='3000ms'")
            cur.execute("SET LOCAL lock_timeout='1000ms'")
            cur.execute("""SELECT s.account_id FROM fluxhub_auth_session s
                JOIN fluxhub_account a ON a.account_id=s.account_id
                WHERE s.access_token_sha256=%s AND s.revoked_at IS NULL
                AND s.access_expires_at>now() AND a.account_status='active'""",(digest,))
            row=cur.fetchone()
        if not row or account_uuid(row[0])!=owner:
            raise PermissionError("credential expired or revoked")
        kind,target,parent=scope
        try:
            if not enabled():
                return {"available":False}
            if kind=="discussion":
                data=discussion_snapshot(db,owner,target,parent)
            elif kind=="chat" and live_enabled() and chat_enabled():
                data=LiveChat(db).snapshot(owner,target)
                data.pop("pollAfterSeconds",None)
            elif kind=="pulse" and live_enabled() and pulse_enabled():
                data=NativePulse(db).snapshot(owner,target)
                # The existing REST contract permits noticing a moment before
                # five participants join. Do not expose its precise extension
                # timing to an observer who has not joined it. The UI uses
                # snapshots for removal, not the hidden activity timestamp.
                for item in data["items"]:
                    if not item["audienceVisible"] and not item["joined"]:
                        item.pop("expiresAt",None)
            else:
                return {"available":False}
            return {"available":True,"data":data}
        except (LiveNotFound,LiveConflict,ValueError,PermissionError):
            # Same response for absent, blocked, ended or ineligible targets.
            return {"available":False}
    finally:
        try:
            db.rollback()
        finally:
            db.close()
