"""Viewer-filtered snapshots on the shared realtime connection.

Scope wakeups are hints, never data. Pulse is sampled on a fixed cadence
rather than broadcasting individual participation changes.
"""
import hashlib
import json
import os
from .native_live_control import identifier, enabled as live_enabled, LiveNotFound, LiveConflict
from .native_live_chat import LiveChat, enabled as chat_enabled
from .native_pulse import NativePulse, ExternalPulse, enabled as pulse_enabled
from .external_pulse_status import identity, scope_id, verified_status
from . import realtime_presence as presence
from .comment_service import list_comments, public_comment_count_sql, owner_pending_comment_count_sql
from .discussion_targets import discussion_count, external_engagement_scope, valid_scope_external_key
from .realtime_events import account_uuid
from .realtime_followers import PUBLIC_CONTENT

PERIODS={"discussion":20.0,"engagement":20.0,"external_engagement":20.0,
         "chat":10.0,"pulse":5.0,"external_pulse":5.0,"reactions":20.0}


def enabled():
    return os.getenv("MOBSTER_REALTIME_SCOPES_ENABLED","false").lower()=="true"


def parse_scopes(value):
    if not isinstance(value,list) or len(value)>2:
        raise ValueError("invalid scopes")
    result=[]
    for item in value:
        if not isinstance(item,dict):
            raise ValueError("invalid scope")
        if item.get("kind")=="reactions":
            if set(item)!={"kind","id","ids"} or item["id"]!="feed" or not isinstance(item["ids"],list) or not 1<=len(item["ids"])<=12:
                raise ValueError("invalid reaction scope")
            ids=tuple(identifier(i) for i in item["ids"])
            if list(ids)!=sorted(set(ids)):
                raise ValueError("reaction identities must be canonical and unique")
            result.append(("reactions","feed",ids))
            continue
        if item.get("kind")=="external_engagement":
            if set(item)!={"kind","id"} or not valid_scope_external_key(item["id"]):
                raise ValueError("invalid external engagement scope")
            result.append(("external_engagement",item["id"],None))
            continue
        if item.get("kind")=="external_pulse":
            if set(item)!={"kind","id","provider","providerStreamId"}:
                raise ValueError("invalid external scope")
            provider,native_id=identity(item["id"],item["provider"],item["providerStreamId"])
            result.append(("external_pulse",item["id"],(provider,native_id)))
            continue
        if set(item) not in ({"kind","id"},{"kind","id","parentId"}):
            raise ValueError("invalid scope")
        kind=item["kind"]
        if not isinstance(kind,str) or kind not in {"discussion","engagement","chat","pulse"}:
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


def scope_keys(scope):
    if scope[0]=="reactions":
        return tuple("discussion:"+target for target in scope[2])
    if scope[0]=="engagement":
        return ("discussion:"+scope[1],)
    return (scope_key(scope),)


def public_scope(scope):
    kind,target,parent=scope
    result={"kind":kind,"id":target}
    if kind=="reactions":
        result["ids"]=list(parent)
    elif kind=="external_pulse":
        result["provider"],result["providerStreamId"]=parent
    elif parent is not None:
        result["parentId"]=parent
    return result


def revision(snapshot):
    raw=json.dumps(snapshot,sort_keys=True,separators=(",",":"),ensure_ascii=True)
    if len(raw.encode())>262144:
        raise ValueError("scope snapshot exceeds transport budget")
    return hashlib.sha256(raw.encode()).hexdigest()


def discussion_snapshot(db,owner,target,parent):
    result=list_comments(db,owner,target,limit=20,parent_id=parent)
    # Reuse the count endpoint's native/external public-like logic.
    result["likeCount"]=discussion_count(db,owner,{"postId":target})["likeCount"]
    return result


def reaction_snapshot(db,owner,ids):
    # A single bounded, viewer-authorized query. Do not resolve external
    # platform counters or expose other viewers' private reactions.
    with db.cursor() as cur:
        cur.execute("""SELECT c.content_id,
            EXISTS (SELECT 1 FROM feed_item_feedback f WHERE f.content_id=c.content_id
                AND f.account_id=%s AND f.feedback_type='like' AND f.is_active),
            EXISTS (SELECT 1 FROM feed_item_feedback f WHERE f.content_id=c.content_id
                AND f.account_id=%s AND f.feedback_type='dislike' AND f.is_active),
            (SELECT count(*) FROM feed_item_feedback f
                JOIN fluxhub_account v ON v.account_id=f.account_id AND v.account_status='active'
                WHERE f.content_id=c.content_id AND f.feedback_type='like' AND f.is_active
                AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
                    (b.blocker_account_id=%s AND b.blocked_account_id=f.account_id)
                    OR (b.blocked_account_id=%s AND b.blocker_account_id=f.account_id))),
            """ + public_comment_count_sql("c.content_id") + """,
            """ + owner_pending_comment_count_sql("c.content_id") + """
            FROM content_item c JOIN fluxhub_account a ON a.account_id=c.creator_account_id
            LEFT JOIN social_post sp ON sp.post_id=c.content_id
            WHERE c.content_id=ANY(%s::uuid[]) AND """+PUBLIC_CONTENT+"""
            AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
                (b.blocker_account_id=%s AND b.blocked_account_id=c.creator_account_id)
                OR (b.blocked_account_id=%s AND b.blocker_account_id=c.creator_account_id))
            ORDER BY c.content_id""",(owner,owner,owner,owner,owner,owner,owner,owner,
                                          owner,owner,owner,owner,owner,list(ids),owner,owner))
        rows=cur.fetchall()
    return {"items":[{"postId":str(cid),"liked":bool(liked),"disliked":bool(disliked),
                      "likeCount":int(likes),"commentCount":int(comments),"pendingCommentCount":int(pending)}
                     for cid,liked,disliked,likes,comments,pending in rows]}


def _authorize(db,digest,owner):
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


def _private_pulse(data):
    for item in data["items"]:
        if not item["audienceVisible"] and not item["joined"]:
            item.pop("expiresAt",None)
    return data


def authorized_scope(connect,digest,owner,scope):
    """Every delivery rechecks credentials and the existing visibility gates."""
    kind,target,parent=scope
    status=None
    if kind=="external_pulse":
        # Authenticate before any provider I/O. Release the DB connection
        # while using the existing shared verifier and its committed budget.
        db=connect()
        try:
            _authorize(db,digest,owner)
        finally:
            try:
                db.rollback()
            finally:
                db.close()
        if not enabled() or not pulse_enabled() or os.getenv(
            "MOBSTER_EXTERNAL_PULSE_ENABLED","false").lower()!="true":
            return {"available":False}
        provider,native_id=identity(target,*parent)
        status=verified_status(connect,target,provider,native_id)
        if status!="live":
            return {"available":False}
    db=connect()
    try:
        _authorize(db,digest,owner)
        try:
            if not enabled():
                return {"available":False}
            if kind=="reactions":
                data=reaction_snapshot(db,owner,parent)
            elif kind=="discussion":
                data=discussion_snapshot(db,owner,target,parent)
            elif kind=="engagement":
                data=discussion_count(db,owner,{"postId":target})
            elif kind=="external_engagement":
                data=external_engagement_scope(db,owner,target)
            elif kind=="chat" and live_enabled() and chat_enabled():
                data=LiveChat(db).snapshot(owner,target)
                data.pop("pollAfterSeconds",None)
            elif kind=="pulse" and live_enabled() and pulse_enabled():
                data=_private_pulse(NativePulse(db).snapshot(owner,target))
            elif kind=="external_pulse" and status=="live" and pulse_enabled() and os.getenv(
                "MOBSTER_EXTERNAL_PULSE_ENABLED","false").lower()=="true":
                data=_private_pulse(ExternalPulse(db,target,status).snapshot(owner,scope_id(target)))
            else:
                return {"available":False}
            if kind in {"chat","pulse"} and presence.enabled():
                with db.cursor() as cur:
                    creator=LiveChat(db)._eligible(cur,owner,target)
                data["presence"]=presence.refresh(db,owner,target,creator)
                db.commit()
            return {"available":True,"data":data}
        except (LiveNotFound,LiveConflict,ValueError,PermissionError):
            return {"available":False}
    finally:
        try:
            db.rollback()
        finally:
            db.close()
