"""Bounded, moderated near-real-time chat. No anonymous posting or auto-approval."""
import os
import unicodedata
from .native_live_control import room_eligibility,camera_admissions, identifier, exact_keys, LiveNotFound, LiveConflict
from .comment_service import _moderator
from .feed_repository import ModeratorAccessDenied


def enabled():
    return os.environ.get("MOBSTER_NATIVE_LIVE_CHAT_ENABLED", "").lower() == "true"


def clean_body(value):
    if not isinstance(value,str) or len(value)>1200:
        raise ValueError("invalid message")
    value = unicodedata.normalize("NFC",value).strip()
    if not 1<=len(value)<=300 or any(unicodedata.category(ch) in {"Cc","Cs","Cf","Zl","Zp"} for ch in value):
        raise ValueError("message must contain 1–300 plain-text characters")
    return value


class LiveChat:
    def __init__(self,connection):
        self.connection=connection

    def _eligible(self,cur,owner,room):
        cur.execute(f"""SELECT c.creator_account_id FROM native_live_room r
            JOIN content_item c ON c.content_id=r.content_id
            JOIN fluxhub_account a ON a.account_id=c.creator_account_id
            JOIN fluxhub_account viewer ON viewer.account_id=%s AND viewer.account_status='active'
            WHERE r.room_id=%s AND {room_eligibility(viewer=owner,viewer_scoped=True,activation=camera_admissions(cur))}
              AND r.room_state='broadcasting' AND r.started_at<=now()
              AND r.scheduled_end>now() AND r.heartbeat_at BETWEEN now()-interval '90 seconds' AND now()
              AND NOT EXISTS (SELECT 1 FROM account_block b
                  WHERE (b.blocker_account_id=%s AND b.blocked_account_id=c.creator_account_id)
                    OR (b.blocker_account_id=c.creator_account_id AND b.blocked_account_id=%s))
            FOR SHARE OF r""",(owner,room,owner,owner))
        row=cur.fetchone()
        if not row:
            raise LiveNotFound("active chat unavailable")
        return str(row[0])

    def snapshot(self,owner,room):
        owner,room=identifier(owner),identifier(room)
        with self.connection.cursor() as cur:
            self._eligible(cur,owner,room)
            cur.execute("""SELECT m.message_id,m.author_id,a.username,m.body,m.state,m.created_at
                FROM native_live_chat_message m JOIN fluxhub_account a ON a.account_id=m.author_id
                WHERE m.room_id=%s AND (m.state='approved' OR (m.state='pending' AND m.author_id=%s))
                  AND m.created_at>now()-interval '24 hours' AND a.account_status='active'
                  AND NOT EXISTS (SELECT 1 FROM account_block b
                    WHERE (b.blocker_account_id=%s AND b.blocked_account_id=m.author_id)
                    OR (b.blocker_account_id=m.author_id AND b.blocked_account_id=%s))
                ORDER BY m.created_at DESC,m.message_id DESC LIMIT 50""",(room,owner,owner,owner))
            rows=cur.fetchall()
        return {"roomId":room,"items":[{"messageId":str(r[0]),"authorId":str(r[1]),
            "authorName":r[2],"body":r[3],"state":r[4],"createdAt":r[5].isoformat()}
            for r in reversed(rows)],"pollAfterSeconds":5}

    def send(self,owner,room,payload):
        owner,room=identifier(owner),identifier(room)
        exact_keys(payload,("messageId","body"))
        mid=identifier(payload["messageId"])
        body=clean_body(payload["body"])
        with self.connection.cursor() as cur:
            # Serialize per-author writes across rooms and instances.
            cur.execute("SELECT account_id FROM fluxhub_account WHERE account_id=%s AND account_status='active' FOR UPDATE",(owner,))
            if not cur.fetchone():
                raise PermissionError("active account required")
            self._eligible(cur,owner,room)
            cur.execute("SELECT room_id,author_id,body,state FROM native_live_chat_message WHERE message_id=%s",(mid,))
            old=cur.fetchone()
            if old:
                if str(old[0])!=room or str(old[1])!=owner or old[2]!=body:
                    raise LiveConflict("message identifier already used")
                return {"messageId":mid,"state":old[3]}
            cur.execute("""SELECT count(*) FROM native_live_chat_message
                WHERE author_id=%s AND created_at>now()-interval '30 seconds'""",(owner,))
            if cur.fetchone()[0]>=5:
                raise LiveConflict("chat sending limit reached")
            cur.execute("""SELECT count(*) FROM native_live_chat_message
                WHERE author_id=%s AND room_id=%s AND state='pending'""",(owner,room))
            if cur.fetchone()[0]>=20:
                raise LiveConflict("too many messages awaiting review")
            cur.execute("""INSERT INTO native_live_chat_message(message_id,room_id,author_id,body)
                VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING message_id""",(mid,room,owner,body))
            if not cur.fetchone():
                raise LiveConflict("message identifier already used")
        return {"messageId":mid,"state":"pending"}

    def remove(self,owner,room,payload):
        owner,room=identifier(owner),identifier(room)
        exact_keys(payload,("messageId",))
        mid=identifier(payload["messageId"])
        with self.connection.cursor() as cur:
            # Author removal remains available after room expiry. Creator removal
            # is scoped to their own rooms and is audited.
            cur.execute("""SELECT m.author_id,c.creator_account_id,m.state FROM native_live_chat_message m
                JOIN native_live_room r ON r.room_id=m.room_id
                JOIN content_item c ON c.content_id=r.content_id
                WHERE m.message_id=%s AND m.room_id=%s
                  AND (m.author_id=%s OR c.creator_account_id=%s) FOR UPDATE OF m""",(mid,room,owner,owner))
            row=cur.fetchone()
            if not row:
                raise LiveNotFound("message unavailable")
            if row[2]!="removed":
                self._review(cur,mid,owner,"removed")
        return {"messageId":mid,"state":"removed"}

    def global_queue(self, reviewer, *, limit=25):
        """All-room moderator queue; prioritize reviewable, currently live rooms."""
        reviewer = identifier(reviewer)
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("limit must be between 1 and 50")
        with self.connection.cursor() as cur:
            _moderator(cur, reviewer)
            cur.execute(f"""SELECT m.message_id, m.room_id, m.author_id, sender.username,
                m.body, m.created_at, c.title,
                COALESCE(({room_eligibility(activation=camera_admissions(cur))}
                    AND sender.account_status='active' AND r.room_state='broadcasting'
                    AND (c.source_type<>'live_session' OR mobster_live_allowed(r.room_id,m.author_id))
                    AND r.started_at<=now() AND r.scheduled_end>now()
                    AND r.heartbeat_at BETWEEN now()-interval '90 seconds' AND now()
                    AND NOT EXISTS (SELECT 1 FROM account_block b
                        WHERE (b.blocker_account_id=m.author_id AND b.blocked_account_id=c.creator_account_id)
                           OR (b.blocker_account_id=c.creator_account_id AND b.blocked_account_id=m.author_id))), FALSE) AS can_approve
                FROM native_live_chat_message m
                JOIN native_live_room r ON r.room_id=m.room_id
                JOIN content_item c ON c.content_id=r.content_id
                JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                JOIN fluxhub_account sender ON sender.account_id=m.author_id
                WHERE m.state='pending' AND m.author_id<>%s
                ORDER BY can_approve DESC, m.created_at, m.message_id LIMIT %s""",
                (reviewer, limit))
            rows = cur.fetchall()
        return {"items": [{"messageId": str(row[0]), "roomId": str(row[1]),
            "authorId": str(row[2]), "authorName": row[3], "body": row[4],
            "createdAt": row[5].isoformat(), "title": row[6],
            "canApprove": bool(row[7])} for row in rows]}

    def review_global(self, reviewer, payload):
        reviewer = identifier(reviewer)
        exact_keys(payload, ("messageId", "decision"))
        mid = identifier(payload["messageId"])
        with self.connection.cursor() as cur:
            _moderator(cur, reviewer)
            cur.execute("SELECT room_id FROM native_live_chat_message WHERE message_id=%s", (mid,))
            row = cur.fetchone()
            if not row:
                raise LiveNotFound("message unavailable")
        # The existing audited, room-scoped reviewer performs its own role,
        # state, self-review, and live eligibility checks under locks.
        return self.review(reviewer, str(row[0]), payload)

    def queue(self,reviewer,room):
        reviewer,room=identifier(reviewer),identifier(room)
        with self.connection.cursor() as cur:
            _moderator(cur,reviewer)
            cur.execute("""SELECT message_id,author_id,body,created_at FROM native_live_chat_message
                WHERE room_id=%s AND state='pending' AND author_id<>%s
                ORDER BY created_at,message_id LIMIT 50""",(room,reviewer))
            rows=cur.fetchall()
        return {"roomId":room,"items":[{"messageId":str(r[0]),"authorId":str(r[1]),
            "body":r[2],"createdAt":r[3].isoformat()} for r in rows]}

    @staticmethod
    def _review(cur,mid,reviewer,decision):
        cur.execute("INSERT INTO native_live_chat_review(message_id,reviewer_id,decision) VALUES (%s,%s,%s)",(mid,reviewer,decision))
        cur.execute("""UPDATE native_live_chat_message SET state=%s,
            body=CASE WHEN %s='removed' THEN '' ELSE body END WHERE message_id=%s""",(decision,decision,mid))

    def review(self,reviewer,room,payload):
        reviewer,room=identifier(reviewer),identifier(room)
        exact_keys(payload,("messageId","decision"))
        mid=identifier(payload["messageId"])
        decision=payload["decision"]
        if decision not in ("approved","removed"):
            raise ValueError("invalid review decision")
        with self.connection.cursor() as cur:
            _moderator(cur,reviewer)
            # Lock room before message to match send ordering.
            cur.execute("SELECT room_id FROM native_live_room WHERE room_id=%s FOR SHARE",(room,))
            if not cur.fetchone():
                raise LiveNotFound("room unavailable")
            cur.execute("SELECT author_id,state FROM native_live_chat_message WHERE room_id=%s AND message_id=%s FOR UPDATE",(room,mid))
            row=cur.fetchone()
            if not row:
                raise LiveNotFound("message unavailable")
            if str(row[0])==reviewer:
                raise ModeratorAccessDenied("cannot review own message")
            if row[1]==decision:
                return {"messageId":mid,"state":decision}
            if row[1]=="removed" or (decision=="approved" and row[1]!="pending"):
                raise LiveConflict("message no longer reviewable")
            if decision=="approved":
                self._eligible(cur,str(row[0]),room)
            self._review(cur,mid,reviewer,decision)
        return {"messageId":mid,"state":decision}
