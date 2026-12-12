"""Private reports and opt-in bounded retention for native Live chat."""
import uuid
from .native_live_control import identifier, exact_keys, LiveNotFound, LiveConflict
from .native_live_chat import LiveChat
from .comment_service import _moderator
from .feed_repository import ModeratorAccessDenied

REASONS = ("spam","harassment","sexual_content","violence","other")
RETENTION_DAYS = 30

class LiveChatReports:
    def __init__(self,connection):
        self.connection=connection

    def submit(self,owner,room,payload):
        owner,room=identifier(owner),identifier(room)
        exact_keys(payload,("messageId","reason"))
        mid=identifier(payload["messageId"])
        reason=payload["reason"]
        if reason not in REASONS:
            raise ValueError("invalid report reason")
        with self.connection.cursor() as cur:
            # Serialize the account's daily report budget across rooms.
            cur.execute("SELECT account_id FROM fluxhub_account WHERE account_id=%s AND account_status='active' FOR UPDATE",(owner,))
            if not cur.fetchone():
                raise PermissionError("active account required")
            LiveChat(self.connection)._eligible(cur,owner,room)
            cur.execute("""SELECT m.author_id FROM native_live_chat_message m
                JOIN fluxhub_account a ON a.account_id=m.author_id
                WHERE m.room_id=%s AND m.message_id=%s AND m.state='approved'
                AND m.created_at>now()-interval '24 hours' AND m.author_id<>%s
                AND a.account_status='active'
                AND NOT EXISTS (SELECT 1 FROM account_block b
                    WHERE (b.blocker_account_id=%s AND b.blocked_account_id=m.author_id)
                       OR (b.blocker_account_id=m.author_id AND b.blocked_account_id=%s))
                FOR SHARE OF m""",(room,mid,owner,owner,owner))
            if not cur.fetchone():
                raise LiveNotFound("message unavailable")
            cur.execute("SELECT 1 FROM native_live_chat_report WHERE reporter_id=%s AND message_id=%s",(owner,mid))
            if cur.fetchone():
                return {"accepted":True}
            cur.execute("""SELECT count(*) FROM native_live_chat_report WHERE reporter_id=%s
                AND created_at>now()-interval '24 hours'""",(owner,))
            if cur.fetchone()[0]>=20:
                raise LiveConflict("daily chat report limit reached")
            cur.execute("""INSERT INTO native_live_chat_report(report_id,message_id,reporter_id,reason)
                VALUES (%s,%s,%s,%s) ON CONFLICT (reporter_id,message_id) DO NOTHING""",
                (str(uuid.uuid4()),mid,owner,reason))
        return {"accepted":True}

    def queue(self,reviewer,limit=25):
        reviewer=identifier(reviewer)
        if type(limit) is not int or not 1<=limit<=50:
            raise ValueError("invalid report limit")
        with self.connection.cursor() as cur:
            _moderator(cur,reviewer)
            cur.execute("""SELECT r.report_id,m.message_id,m.room_id,m.author_id,a.username,
                r.reason,m.body,m.state,r.created_at,c.title
                FROM native_live_chat_report r
                JOIN native_live_chat_message m ON m.message_id=r.message_id
                JOIN native_live_room room ON room.room_id=m.room_id
                JOIN content_item c ON c.content_id=room.content_id
                JOIN fluxhub_account a ON a.account_id=m.author_id
                WHERE r.state='pending' AND r.reporter_id<>%s AND m.author_id<>%s
                ORDER BY r.created_at,r.report_id LIMIT %s""",(reviewer,reviewer,limit))
            rows=cur.fetchall()
        return {"items":[{"reportId":str(r[0]),"messageId":str(r[1]),"roomId":str(r[2]),
            "authorId":str(r[3]),"authorName":r[4],"reason":r[5],"body":r[6],
            "contentState":r[7],"createdAt":r[8].isoformat(),"title":r[9]} for r in rows]}

    def review(self,reviewer,payload):
        reviewer=identifier(reviewer)
        exact_keys(payload,("reportId","decision"))
        rid=identifier(payload["reportId"])
        decision=payload["decision"]
        if decision not in ("dismissed","removed"):
            raise ValueError("invalid report decision")
        with self.connection.cursor() as cur:
            _moderator(cur,reviewer)
            cur.execute("SELECT message_id FROM native_live_chat_report WHERE report_id=%s",(rid,))
            found=cur.fetchone()
            if not found:
                raise LiveNotFound("report unavailable")
            mid=found[0]
            # Lock message first, consistent with retention cascade.
            cur.execute("SELECT author_id,state FROM native_live_chat_message WHERE message_id=%s FOR UPDATE",(mid,))
            message=cur.fetchone()
            if not message:
                raise LiveNotFound("message unavailable")
            cur.execute("""SELECT reporter_id,state FROM native_live_chat_report
                WHERE report_id=%s AND message_id=%s FOR UPDATE""",(rid,mid))
            report=cur.fetchone()
            if not report:
                raise LiveNotFound("report unavailable")
            if reviewer in (str(report[0]),str(message[0])):
                raise ModeratorAccessDenied("independent reviewer required")
            if report[1]==decision:
                return {"reportId":rid,"state":decision}
            if report[1]!="pending":
                raise LiveConflict("report already reviewed")
            if decision=="removed" and message[1]!="removed":
                LiveChat._review(cur,mid,reviewer,"removed")
            cur.execute("""UPDATE native_live_chat_report SET state=%s,reviewer_id=%s,reviewed_at=now()
                WHERE report_id=%s""",(decision,reviewer,rid))
        return {"reportId":rid,"state":decision}


def cleanup_chat(connection, *, limit=200):
    """One bounded transaction; caller commits. Never touches media or other feeds."""
    if type(limit) is not int or not 1<=limit<=500:
        raise ValueError("invalid cleanup limit")
    with connection.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_xact_lock(1836019554,39)")
        if not cur.fetchone()[0]:
            return {"deleted":0,"busy":True}
        # Hard 30-day maximum policy, including pending reports. Reports and
        # moderation records cascade. No separate copy of message bodies.
        cur.execute("""WITH expired AS (
            SELECT message_id FROM native_live_chat_message
            WHERE created_at<now()-(%s * interval '1 day')
            ORDER BY created_at,message_id LIMIT %s FOR UPDATE SKIP LOCKED
            )
            DELETE FROM native_live_chat_message m USING expired
            WHERE m.message_id=expired.message_id""",(RETENTION_DAYS,limit))
        return {"deleted":cur.rowcount,"busy":False}
