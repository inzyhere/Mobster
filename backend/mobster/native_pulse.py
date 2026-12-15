"""Ephemeral native-room audience expression; no public participant records."""
import os
from .native_live_control import identifier, exact_keys, LiveNotFound, LiveConflict
from .native_live_chat import LiveChat

EXPRESSIONS=frozenset(("excited","amused","surprised","curious","confused",
                      "appreciative","disagreeing","frustrated"))
PRIVACY_FLOOR=5


def enabled():
    return os.getenv("MOBSTER_NATIVE_PULSE_ENABLED","false").lower()=="true"


def expression(value):
    if not isinstance(value,str) or value not in EXPRESSIONS:
        raise ValueError("invalid Pulse expression")
    return value


def public_moment(mid,started,expires,counts,joined):
    total=sum(counts.values())
    visible=total>=PRIVACY_FLOOR
    return {"momentId":str(mid),"startedAt":started.isoformat(),"expiresAt":expires.isoformat(),
            "participantCount":total if visible else 0,
            "expressionCounts":counts if visible else {},
            "audienceVisible":visible,"joined":bool(joined)}


class NativePulse:
    def __init__(self,connection):
        self.connection=connection

    def _room(self,cur,owner,room):
        creator=LiveChat(self.connection)._eligible(cur,owner,room)
        cur.execute("SELECT native_room_id FROM mobster_pulse_scope WHERE scope_id=%s",(room,))
        scope=cur.fetchone()
        if scope and str(scope[0])!=room:
            raise LiveConflict("Pulse scope conflict")
        cur.execute("SELECT paused FROM mobster_pulse_room_pause WHERE room_id=%s",(room,))
        row=cur.fetchone()
        return creator,bool(row and row[0])

    def _actor(self,cur,owner,room):
        # Serialize only actions by the same account in this room. No shared
        # moment counter is written on each viewer action.
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                    ("mobster:pulse:"+room+":"+owner,))

    def _ensure_scope(self,cur,room):
        cur.execute("""INSERT INTO mobster_pulse_scope(scope_id,native_room_id)
            VALUES (%s,%s) ON CONFLICT(scope_id) DO NOTHING""",(room,room))
        cur.execute("SELECT 1 FROM mobster_pulse_scope WHERE scope_id=%s AND native_room_id=%s",(room,room))
        if not cur.fetchone():
            raise LiveConflict("Pulse scope conflict")

    def _rate(self,cur,owner,room,seconds):
        self._ensure_scope(cur,room)
        cur.execute("""INSERT INTO mobster_pulse_rate(room_id,account_id,last_action_at)
            VALUES (%s,%s,statement_timestamp()) ON CONFLICT(room_id,account_id)
            DO UPDATE SET last_action_at=EXCLUDED.last_action_at
            WHERE mobster_pulse_rate.last_action_at<=statement_timestamp()-%s*interval '1 second'
            RETURNING account_id""",(room,owner,seconds))
        if not cur.fetchone():
            raise LiveConflict("Pulse action rate limited")

    def _moment(self,cur,room,mid):
        # Shared lock protects against cleanup; joins do not update this row.
        cur.execute("""SELECT started_at,hard_expires_at FROM mobster_pulse_moment
            WHERE room_id=%s AND moment_id=%s AND hard_expires_at>statement_timestamp()
            FOR SHARE""",(room,mid))
        row=cur.fetchone()
        if not row:
            raise LiveNotFound("Pulse moment unavailable")
        cur.execute("""SELECT LEAST(%s,COALESCE(max(activity_at),%s)+interval '30 seconds')
            >statement_timestamp() FROM mobster_pulse_participant WHERE moment_id=%s""",
            (row[1],row[0],mid))
        if not cur.fetchone()[0]:
            raise LiveNotFound("Pulse moment faded")

    def snapshot(self,owner,room):
        owner,room=identifier(owner),identifier(room)
        with self.connection.cursor() as cur:
            creator,paused=self._room(cur,owner,room)
            if paused:
                return {"roomId":room,"paused":True,"canManage":creator==owner,"items":[]}
            # Bound the read to recent moments and use one consistent SQL snapshot.
            # The final realtime gateway must coalesce aggregate computation rather
            # than recompute it for every subscribed viewer.
            cur.execute("""WITH moments AS (
                SELECT moment_id,started_at,hard_expires_at FROM mobster_pulse_moment
                WHERE room_id=%s AND hard_expires_at>statement_timestamp()
                ORDER BY started_at DESC,moment_id DESC LIMIT 64
            ), active AS (
                SELECT m.moment_id,m.started_at,LEAST(m.hard_expires_at,
                    COALESCE(max(p.activity_at),m.started_at)+interval '30 seconds') expires
                FROM moments m LEFT JOIN mobster_pulse_participant p ON p.moment_id=m.moment_id
                GROUP BY m.moment_id,m.started_at,m.hard_expires_at
                HAVING LEAST(m.hard_expires_at,COALESCE(max(p.activity_at),m.started_at)+interval '30 seconds')
                    >statement_timestamp()
                ORDER BY m.started_at DESC,m.moment_id DESC LIMIT 8
            )
            SELECT m.moment_id,m.started_at,m.expires,p.expression,count(a.account_id),
                COALESCE(bool_or(a.account_id=%s),false)
            FROM active m LEFT JOIN mobster_pulse_participant p
                ON p.moment_id=m.moment_id AND p.expression IS NOT NULL
            LEFT JOIN fluxhub_account a ON a.account_id=p.account_id AND a.account_status='active'
            GROUP BY m.moment_id,m.started_at,m.expires,p.expression
            ORDER BY m.started_at DESC,m.moment_id DESC""",(room,owner))
            rows=cur.fetchall()
        moments={}
        for mid,started,expires,feeling,count,joined in rows:
            item=moments.setdefault(mid,[started,expires,{},False])
            if feeling in EXPRESSIONS and count:
                item[2][feeling]=count
            item[3]=item[3] or joined
        return {"roomId":room,"paused":False,"canManage":creator==owner,
                "items":[public_moment(mid,*data) for mid,data in moments.items()]}

    def create(self,owner,room,payload):
        owner,room=identifier(owner),identifier(room)
        exact_keys(payload,("momentId","expression"))
        mid=identifier(payload["momentId"])
        feeling=expression(payload["expression"])
        with self.connection.cursor() as cur:
            self._actor(cur,owner,room)
            _,paused=self._room(cur,owner,room)
            if paused:
                raise LiveConflict("Pulse paused")
            cur.execute("SELECT room_id,initiator_id FROM mobster_pulse_moment WHERE moment_id=%s",(mid,))
            existing=cur.fetchone()
            if existing:
                if tuple(map(str,existing))!=(room,owner):
                    raise LiveConflict("Pulse identifier already used")
                return {"momentId":mid}
            self._rate(cur,owner,room,4)
            cur.execute("""INSERT INTO mobster_pulse_moment(moment_id,room_id,initiator_id,started_at,hard_expires_at)
                VALUES (%s,%s,%s,statement_timestamp(),statement_timestamp()+interval '90 seconds')
                ON CONFLICT DO NOTHING RETURNING started_at""",(mid,room,owner))
            row=cur.fetchone()
            if not row:
                raise LiveConflict("Pulse identifier already used")
            cur.execute("""INSERT INTO mobster_pulse_participant(moment_id,account_id,expression,activity_at)
                VALUES (%s,%s,%s,%s)""",(mid,owner,feeling,row[0]))
        return {"momentId":mid}

    def join(self,owner,room,mid,payload):
        owner,room,mid=identifier(owner),identifier(room),identifier(mid)
        exact_keys(payload,("expression",))
        feeling=expression(payload["expression"])
        with self.connection.cursor() as cur:
            self._actor(cur,owner,room)
            _,paused=self._room(cur,owner,room)
            if paused:
                raise LiveConflict("Pulse paused")
            self._moment(cur,room,mid)
            cur.execute("""SELECT expression FROM mobster_pulse_participant
                WHERE moment_id=%s AND account_id=%s""",(mid,owner))
            old=cur.fetchone()
            if old and old[0]==feeling:
                return {"momentId":mid,"joined":True}
            self._rate(cur,owner,room,1)
            cur.execute("""INSERT INTO mobster_pulse_participant(moment_id,account_id,expression,activity_at)
                VALUES (%s,%s,%s,statement_timestamp()) ON CONFLICT(moment_id,account_id)
                DO UPDATE SET expression=EXCLUDED.expression,activity_at=EXCLUDED.activity_at""",
                (mid,owner,feeling))
        return {"momentId":mid,"joined":True}

    def leave(self,owner,room,mid):
        owner,room,mid=identifier(owner),identifier(room),identifier(mid)
        with self.connection.cursor() as cur:
            self._actor(cur,owner,room)
            # Withdrawal is allowed after pause, end or block. Never extend TTL.
            cur.execute("""UPDATE mobster_pulse_participant p SET expression=NULL
                FROM mobster_pulse_moment m WHERE m.moment_id=p.moment_id
                AND m.room_id=%s AND m.moment_id=%s AND p.account_id=%s
                AND p.expression IS NOT NULL""",(room,mid,owner))
        return {"momentId":mid,"left":True}

    def pause(self,owner,room,payload):
        owner,room=identifier(owner),identifier(room)
        exact_keys(payload,("paused",))
        if type(payload["paused"]) is not bool:
            raise ValueError("invalid Pulse pause")
        with self.connection.cursor() as cur:
            # Serialize with room eligibility's shared lock before changing pause.
            cur.execute("SELECT room_id FROM native_live_room WHERE room_id=%s FOR UPDATE",(room,))
            creator,_=self._room(cur,owner,room)
            if creator!=owner:
                raise PermissionError("room creator required")
            cur.execute("""INSERT INTO mobster_pulse_room_pause(room_id,paused) VALUES (%s,%s)
                ON CONFLICT(room_id) DO UPDATE SET paused=EXCLUDED.paused""",(room,payload["paused"]))
            if payload["paused"]:
                cur.execute("DELETE FROM mobster_pulse_moment WHERE room_id=%s",(room,))
        return {"roomId":room,"paused":payload["paused"]}


def cleanup(connection):
    with connection.cursor() as cur:
        cur.execute("""WITH expired AS (SELECT moment_id FROM mobster_pulse_moment
            WHERE hard_expires_at<=now() ORDER BY hard_expires_at LIMIT 200 FOR UPDATE SKIP LOCKED)
            DELETE FROM mobster_pulse_moment m USING expired e WHERE m.moment_id=e.moment_id""")
        moments=cur.rowcount
        cur.execute("""WITH expired AS (SELECT room_id,account_id FROM mobster_pulse_rate
            WHERE last_action_at<now()-interval '2 minutes' ORDER BY last_action_at
            LIMIT 1000 FOR UPDATE SKIP LOCKED)
            DELETE FROM mobster_pulse_rate r USING expired e
            WHERE r.room_id=e.room_id AND r.account_id=e.account_id""")
        rates=cur.rowcount
        cur.execute("""WITH expired AS (SELECT stream_key FROM mobster_pulse_live_check
            WHERE expires_at<now()-interval '2 minutes' LIMIT 1000 FOR UPDATE SKIP LOCKED)
            DELETE FROM mobster_pulse_live_check c USING expired e WHERE c.stream_key=e.stream_key""")
        cur.execute("""DELETE FROM mobster_pulse_provider_budget WHERE utc_day<
            (now() AT TIME ZONE 'UTC')::date-2""")
        cur.execute("""WITH unused AS (
            SELECT scope_id FROM mobster_pulse_scope s WHERE external_key IS NOT NULL
            AND NOT EXISTS (SELECT 1 FROM mobster_pulse_moment m WHERE m.room_id=s.scope_id)
            AND NOT EXISTS (SELECT 1 FROM mobster_pulse_rate r WHERE r.room_id=s.scope_id)
            LIMIT 200 FOR UPDATE OF s SKIP LOCKED)
            DELETE FROM mobster_pulse_scope s USING unused u WHERE s.scope_id=u.scope_id
            AND NOT EXISTS (SELECT 1 FROM mobster_pulse_moment m WHERE m.room_id=s.scope_id)
            AND NOT EXISTS (SELECT 1 FROM mobster_pulse_rate r WHERE r.room_id=s.scope_id)""")
        return {"moments":moments,"rateRecords":rates}


class ExternalPulse(NativePulse):
    """Same moment contract with a separately verified external stream scope."""
    def __init__(self,connection,key,status):
        from .external_pulse_status import scope_id
        super().__init__(connection)
        self.key=key
        self.scope=scope_id(key)
        self.status=status

    def _room(self,cur,owner,room):
        if room!=self.scope or self.status!="live":
            raise LiveNotFound("external live stream unavailable")
        cur.execute("SELECT 1 FROM fluxhub_account WHERE account_id=%s AND account_status='active'",(owner,))
        if not cur.fetchone():
            raise PermissionError("active account required")
        cur.execute("SELECT external_key FROM mobster_pulse_scope WHERE scope_id=%s",(room,))
        scope=cur.fetchone()
        if scope and scope[0]!=self.key:
            raise LiveConflict("Pulse scope conflict")
        return None,False

    def _ensure_scope(self,cur,room):
        if room!=self.scope:
            raise ValueError("external Pulse scope mismatch")
        cur.execute("""INSERT INTO mobster_pulse_scope(scope_id,external_key)
            VALUES (%s,%s) ON CONFLICT(scope_id) DO NOTHING""",(room,self.key))
        cur.execute("SELECT 1 FROM mobster_pulse_scope WHERE scope_id=%s AND external_key=%s FOR SHARE",
                    (room,self.key))
        if not cur.fetchone():
            raise LiveConflict("Pulse scope conflict")

    def leave(self,owner,room,mid):
        # A UUID collision must never expose another stream's scope.
        with self.connection.cursor() as cur:
            cur.execute("SELECT 1 FROM mobster_pulse_scope WHERE scope_id=%s AND external_key=%s FOR SHARE",
                        (room,self.key))
            if not cur.fetchone():
                return {"momentId":identifier(mid),"left":True}
        return super().leave(owner,room,mid)

    def snapshot(self,owner,room):
        with self.connection.cursor() as cur:
            self._room(cur,owner,room)
            cur.execute("SELECT 1 FROM mobster_pulse_scope WHERE scope_id=%s AND external_key=%s",
                        (room,self.key))
            if not cur.fetchone():
                return {"streamId":self.key,"paused":False,"canManage":False,"items":[]}
        result=super().snapshot(owner,room)
        result.pop("roomId",None)
        result["streamId"]=self.key
        return result

    def pause(self,owner,room,payload):
        raise PermissionError("external creator control unavailable")
