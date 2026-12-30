from .ephemeral_api import check, uid, current_session, enabled, pair_lock, Problem
from .notification_service import emit_new_follower


def privacy(c, owner):
    c.execute("""SELECT account_mode,allow_message_requests,privacy_revision
        FROM mobster_account_privacy WHERE account_id=%s""", (owner,))
    mode, requests, rev = c.fetchone() or ("public", True, 0)
    c.execute("SELECT drain_until FROM mobster_private_media_transition WHERE account_id=%s", (owner,))
    pending = c.fetchone()
    result={"accountMode":mode, "allowMessageRequests":requests, "revision":rev}
    if pending:
        result["privatePendingUntil"]=pending[0].isoformat()
    return result


def clear_request(c,owner,target):
    c.execute("DELETE FROM mobster_follow_request WHERE requester_id=%s AND recipient_id=%s",(owner,target))
    if c.rowcount:
        c.execute("SELECT mobster_realtime_emit(%s,'relationships')",(target,))
        c.execute("SELECT mobster_realtime_emit(%s,'relationships')",(owner,))


def requested(c, owner, target, following):
    c.execute("SELECT account_id FROM fluxhub_account WHERE account_id=%s FOR SHARE", (target,))
    if not following:
        clear_request(c,owner,target)
        return False
    c.execute("""SELECT EXISTS(SELECT FROM account_follow WHERE follower_account_id=%s AND followed_account_id=%s),
        mobster_audience(%s,%s,'signed_in')""", (owner,target,owner,target))
    already, allowed = c.fetchone()
    if allowed or already:
        clear_request(c,owner,target)
        return False
    if privacy(c,target)["accountMode"]!="private" or not enabled("FOLLOW_APPROVAL"):
        # Legacy relationship writer maps ValueError to a public client error.
        raise ValueError("account unavailable")
    c.execute("""INSERT INTO mobster_follow_request(requester_id,recipient_id)
        VALUES(%s,%s) ON CONFLICT DO NOTHING""", (owner,target))
    if c.rowcount:
        c.execute("SELECT mobster_realtime_emit(%s,'relationships')",(target,))
        c.execute("SELECT mobster_realtime_emit(%s,'relationships')",(owner,))
    return True


def handle(c, req):
    owner, path, method = req.owner, req.route, req.method
    if req.path=="me/privacy":
        if method=="GET":
            from .signup_privacy import private_signup_available
            return dict(privacy(c,owner),privateEnrollment=private_signup_available(c))
        check(method=="PATCH",405)
        body=req.body("accountMode","allowMessageRequests","expectedRevision")
        current_session(c,owner,req.token,confirm=True)
        c.execute("SELECT account_id FROM fluxhub_account WHERE account_id=%s FOR NO KEY UPDATE",(owner,))
        old=privacy(c,owner)
        check(body["expectedRevision"]==old["revision"],409,"privacy_changed")
        mode=body["accountMode"]
        check(mode in ("public","private") and type(body["allowMessageRequests"]) is bool)
        if mode=="private":
            from .private_media_gateway import available, start_drain
            c.execute("SELECT row_security_active('content_item')")
            check(c.fetchone()[0] and enabled("PRIVATE_DELIVERY_VERIFIED") and available(),503,"delivery_not_protected")
            if old["accountMode"]!="private":
                from .signup_privacy import private_signup_available
                check(private_signup_available(c),503,"private_enrollment_disabled")
                pending = start_drain(c,owner)
                if pending:
                    return dict(old,privatePendingUntil=pending,privateEnrollment=True)
            c.execute("UPDATE mobster_story_batch SET audience='followers',revision=revision+1 WHERE owner_id=%s AND state IN ('published','uploading')",(owner,))
            c.execute("""UPDATE native_live_room r SET audience='followers' FROM content_item i
              WHERE r.content_id=i.content_id AND i.creator_account_id=%s AND r.room_state IN ('scheduled','broadcasting')""",(owner,))
        c.execute("""INSERT INTO mobster_account_privacy(account_id,account_mode,allow_message_requests,privacy_revision)
            VALUES(%s,%s,%s,1) ON CONFLICT(account_id) DO UPDATE SET
            account_mode=excluded.account_mode,allow_message_requests=excluded.allow_message_requests,
            privacy_revision=mobster_account_privacy.privacy_revision+1,updated_at=now()""",
                  (owner,mode,body["allowMessageRequests"]))
        from .private_media_gateway import clear_drain
        clear_drain(c,owner)
        if old["accountMode"]=="private" and mode=="public":
            # Existing approved followers remain unchanged. New requests
            # become approved atomically with the visibility transition.
            c.execute("""INSERT INTO account_follow(follower_account_id,followed_account_id)
                SELECT r.requester_id,r.recipient_id FROM mobster_follow_request r
                JOIN fluxhub_account a ON a.account_id=r.requester_id AND a.account_status='active'
                WHERE r.recipient_id=%s AND NOT EXISTS(SELECT FROM account_block b WHERE
                (b.blocker_account_id,b.blocked_account_id) IN ((r.requester_id,r.recipient_id),(r.recipient_id,r.requester_id)))
                ON CONFLICT DO NOTHING RETURNING follower_account_id""",(owner,))
            for follower, in c.fetchall():
                emit_new_follower(c.connection,owner,str(follower))
            c.execute("DELETE FROM mobster_follow_request WHERE recipient_id=%s RETURNING requester_id",(owner,))
            for requester, in c.fetchall():
                c.execute("SELECT mobster_realtime_emit(%s,'relationships')",(requester,))
            c.execute("SELECT mobster_realtime_emit(%s,'relationships')",(owner,))
        c.execute("SELECT mobster_realtime_emit(%s,'profile')",(owner,))
        from .signup_privacy import private_signup_available
        return dict(privacy(c,owner),privateEnrollment=private_signup_available(c))
    if req.path=="me/follow-requests" and method=="GET":
        from .creator_assets import AVATAR_GATE, AVATAR_LOOKUP, avatar_id
        from .follow_inbox_cursor import seek_page, use_seek
        # One fixed SQL projection under the same viewer transaction, preserving
        # legacy pagination, ordering, block checks, and avatar eligibility.
        # A profile avatar has at most one row per account (primary key).
        inbox = """ FROM mobster_follow_request r
            JOIN fluxhub_account a ON a.account_id=r.requester_id AND a.account_status='active'
            WHERE recipient_id=%s AND NOT EXISTS(SELECT FROM account_block b WHERE
            (b.blocker_account_id,b.blocked_account_id) IN ((r.requester_id,r.recipient_id),(r.recipient_id,r.requester_id)))"""
        order = " ORDER BY r.created_at DESC,r.requester_id"
        projected = ("""SELECT a.account_id,a.username,a.display_name,("""
                     + AVATAR_LOOKUP + " WHERE av.account_id = a.account_id AND "
                     + AVATAR_GATE + ")")
        def item(i,n,d,avatar):
            return {"accountId":i,"username":"" if n.startswith("m_") else n,
                    "displayName":d or ("" if n.startswith("m_") else n) or "Mobster member",
                    "avatarAssetId":str(avatar) if avatar else None}
        if use_seek(req):
            return seek_page(c, req, projected, inbox, item)
        if enabled("FOLLOW_INBOX_BATCH"):
            return req.page(c, projected + inbox + order, (owner,), item)
        return req.page(c, "SELECT a.account_id,a.username,a.display_name" + inbox + order, (owner,),
                        lambda i,n,d: item(i,n,d,avatar_id(c.connection,i)))
    if len(path)<3:
        raise Problem()
    target=uid(path[2])
    c.execute("SELECT account_id FROM fluxhub_account WHERE account_id=%s FOR SHARE",(owner,))
    pair_lock(c,owner,target)
    if path[1]=="followers" and len(path)==3 and method=="DELETE":
        c.execute("DELETE FROM account_follow WHERE followed_account_id=%s AND follower_account_id=%s",(owner,target))
        clear_request(c,target,owner)
        return {"removed": True}
    if path[1]=="follow-requests" and len(path)==4 and method=="POST":
        check(path[3] in ("approve","decline"))
        c.execute("""SELECT 1 FROM mobster_follow_request WHERE requester_id=%s AND recipient_id=%s FOR UPDATE""",(target,owner))
        check(c.fetchone(),404)
        if path[3]=="approve":
            c.execute("""SELECT 1 FROM fluxhub_account a WHERE account_id=%s AND account_status='active'
                AND NOT EXISTS(SELECT FROM account_block b WHERE
                  (b.blocker_account_id,b.blocked_account_id) IN ((%s,%s),(%s,%s)))""",
                (target,owner,target,target,owner))
            check(c.fetchone(),404)
            c.execute("SELECT set_config('mobster.approver',%s,true)",(owner,))
            c.execute("""INSERT INTO account_follow(follower_account_id,followed_account_id)
                SELECT %s,%s WHERE NOT EXISTS(SELECT FROM account_block
                WHERE (blocker_account_id,blocked_account_id) IN ((%s,%s),(%s,%s)))
                ON CONFLICT DO NOTHING""",(target,owner,target,owner,owner,target))
            if c.rowcount:
                emit_new_follower(c.connection,owner,target)
        clear_request(c,target,owner)
        return {"approved":path[3]=="approve"}
    raise Problem()
