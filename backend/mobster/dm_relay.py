"""Personal to-device relay. Never decrypt, log, index or push message bodies."""
import base64
import json
import uuid
from psycopg.types.json import Jsonb
from .ephemeral_api import Problem, check, current_session, fingerprint, pair_lock, uid, enabled

ACTIVE=""" FROM mobster_dm_device d JOIN fluxhub_auth_session s USING(session_id)
 JOIN fluxhub_account a ON a.account_id=d.account_id WHERE a.account_status='active'
 AND s.revoked_at IS NULL AND s.account_id=d.account_id AND d.state='verified'"""


def mx(owner):
    return "@"+str(owner)+":mobster.online"


def eligibility(c, sender, recipient):
    check(sender!=recipient)
    c.execute("""SELECT coalesce(p.allow_message_requests,true),coalesce(p.account_mode,'public'),
        EXISTS(SELECT FROM account_follow WHERE follower_account_id=%s AND followed_account_id=%s),
        EXISTS(SELECT FROM account_follow WHERE follower_account_id=%s AND followed_account_id=%s)
        FROM fluxhub_account a LEFT JOIN mobster_account_privacy p USING(account_id)
        WHERE a.account_id=%s AND account_status='active' AND NOT EXISTS(SELECT FROM account_block WHERE
         (blocker_account_id,blocked_account_id) IN ((%s,%s),(%s,%s)))""",
         (sender,recipient,recipient,sender,recipient,sender,recipient,recipient,sender))
    row=c.fetchone()
    if not row:
        return "unavailable"
    requests,mode,approved,reverse=row
    if mode=="private" and not approved:
        return "unavailable"
    if approved and reverse:
        return "inbox"
    return "request" if requests else "unavailable"


def directory(c,users):
    c.execute("""SELECT d.device_id,d.account_id,d.public_bundle"""+ACTIVE+
              " AND d.account_id=ANY(%s::uuid[]) ORDER BY d.device_id FOR SHARE OF d",(users,))
    return {str(i):(str(a),bundle) for i,a,bundle in c.fetchall()}


def verified(c,r):
    c.execute("SELECT d.device_id"+ACTIVE+" AND d.session_id=%s AND d.account_id=%s",(r.session,r.owner))
    row=c.fetchone()
    check(row,403,"unverified_device")
    return str(row[0])


def keys(c,r,device,body):
    otks=body.get("one_time_keys",{})
    check(isinstance(otks,dict) and len(otks)<=100)
    for key,value in otks.items():
        check(key.startswith("signed_curve25519:") and len(key)<128 and isinstance(value,dict)
              and "signatures" in value and len(json.dumps(value))<=1500)
        c.execute("""INSERT INTO mobster_dm_one_time_key(device_id,key_id,public_key)
          VALUES (%s,%s,%s) ON CONFLICT DO NOTHING""",(device,key,Jsonb(value)))
    c.execute("SELECT count(*) FROM mobster_dm_one_time_key WHERE device_id=%s AND claimed_at IS NULL",(device,))
    count=c.fetchone()[0]
    check(count<=100,429)
    return {"one_time_key_counts":{"signed_curve25519":count}}


def devices(c,r):
    path,owner,method=r.route,r.owner,r.method
    if method=="GET" and len(path)==2:
        c.execute("""SELECT device_id,state,session_id=%s FROM mobster_dm_device
         WHERE account_id=%s AND state<>'revoked' ORDER BY created_at""",(r.session,owner))
        return {"items":[dict(deviceId=i,state=s,current=mine) for i,s,mine in c.fetchall()]}
    current_session(c,owner,r.token,confirm=True)
    c.execute("SELECT account_id FROM fluxhub_account WHERE account_id=%s FOR UPDATE",(owner,))
    if method=="POST" and len(path)==2:
        body=r.body("deviceId","device_keys","one_time_keys","identity")
        device=uid(body["deviceId"])
        bundle=body["device_keys"]
        check(bundle["device_id"]==device and bundle["user_id"]==mx(owner)
              and bundle["keys"]["ed25519:"+device] and bundle["keys"]["curve25519:"+device]
              and "signatures" in bundle and len(json.dumps(bundle))<8192)
        c.execute("SELECT device_id,public_bundle,state FROM mobster_dm_device WHERE session_id=%s",(r.session,))
        existing=c.fetchone()
        if existing:
            check(str(existing[0])==device and existing[1]==bundle and existing[2]!="revoked",409)
            state=existing[2]
        else:
            c.execute("SELECT count(*) FROM mobster_dm_device WHERE account_id=%s AND state<>'revoked'",(owner,))
            check(c.fetchone()[0]<4,429,"device_limit")
            c.execute("INSERT INTO mobster_dm_identity(account_id) VALUES(%s) ON CONFLICT DO NOTHING",(owner,))
            state="verified" if c.rowcount else "pending"
            if state=="verified":
                identity=body["identity"]
                check(set(identity)=={"master_keys","self_signing_keys","user_signing_keys"}
                     and all(k["user_id"]==mx(owner) for k in identity.values()))
                c.execute("UPDATE mobster_dm_identity SET signing_bundle=%s WHERE account_id=%s",(Jsonb(identity),owner))
            c.execute("INSERT INTO mobster_dm_device(device_id,account_id,session_id,public_bundle,state) VALUES(%s,%s,%s,%s,%s)",
                    (device,owner,r.session,Jsonb(bundle),state))
        return dict(keys(c,r,device,body),deviceId=device,state=state)
    source=verified(c,r)
    key=uid(path[2])
    if method=="DELETE":
        c.execute("UPDATE mobster_dm_device SET state='revoked',revoked_at=now() WHERE account_id=%s AND device_id=%s",(owner,key))
        check(c.rowcount,404)
        c.execute("DELETE FROM mobster_dm_envelope WHERE device_id=%s",(key,))
        c.execute("DELETE FROM mobster_dm_transfer WHERE source=%s OR destination=%s",(key,key))
    elif path[3:]==["verify"] and method=="POST":
        check(source!=key and enabled("DM_DEVICE_LINKING"),403)
        body=r.body("device_keys")
        bundle=body["device_keys"]
        check(bundle["device_id"]==key and bundle["user_id"]==mx(owner))
        c.execute("""UPDATE mobster_dm_device SET state='verified',public_bundle=%s
            WHERE device_id=%s AND account_id=%s AND state='pending'
              AND public_bundle->'keys'=%s""",(Jsonb(bundle),key,owner,Jsonb(bundle["keys"])))
        check(c.rowcount,409)
    else:
        raise Problem()
    c.execute("UPDATE mobster_dm_identity SET revision=revision+1 WHERE account_id=%s",(owner,))
    return {"updated":True}


def conversation(c,r,peer):
    owner=r.owner
    pair_lock(c,owner,peer)
    low,high=sorted((owner,peer))
    allowed=eligibility(c,owner,peer)
    c.execute("""SELECT conversation_id,state,initiator,updated_at<now()-interval '30 days'
        FROM mobster_dm_conversation WHERE low_id=%s AND high_id=%s FOR UPDATE""",(low,high))
    row=c.fetchone()
    if row and row[1]=="accepted":
        c.execute("SELECT mobster_audience(%s,%s,'signed_in')",(owner,peer))
        check(c.fetchone()[0],404)
        return {"conversationId":row[0],"state":"accepted"}
    check(allowed!="unavailable",404)
    if row and row[1]=="request":
        return {"conversationId":row[0],"state":"request"}
    check(not row or (row[1]=="declined" and row[3]),403,"permission_revoked")
    state="accepted" if allowed=="inbox" else "request"
    c.execute("""INSERT INTO mobster_dm_conversation(conversation_id,low_id,high_id,initiator,state)
       VALUES(%s,%s,%s,%s,%s) ON CONFLICT(low_id,high_id) DO UPDATE SET state=excluded.state,
       initiator=excluded.initiator,updated_at=now(),created_at=now() RETURNING conversation_id""",
       (uuid.uuid4(),low,high,owner,state))
    return {"conversationId":c.fetchone()[0],"state":state}


def cipher(value,maximum=16384):
    # Require the Matrix encrypted event container. Reject clear event types and side-channel fields.
    check(type(value) is dict and set(value)=={"algorithm","sender_key","ciphertext"}
        and value["algorithm"]=="m.olm.v1.curve25519-aes-sha2" and len(value["ciphertext"])==1)
    obj=next(iter(value["ciphertext"].values()))
    check(set(obj)=={"body","type"} and obj["type"] in (0,1) and len(obj["body"])>16)
    base64.b64decode(obj["body"]+"="*(-len(obj["body"])%4),validate=True)
    raw=json.dumps(value,separators=(",",":")).encode()
    check(len(raw)<=maximum,413)
    return raw


def send(c,r,conv,device,peer,state,initiator):
    data=r.body("messageId","envelopes")
    message=uid(data["messageId"])
    check(message==r.operation())
    c.execute("SELECT sender_device,fingerprint FROM mobster_dm_message WHERE message_id=%s AND conversation_id=%s",
              (message,conv))
    prior=c.fetchone()
    if prior:
        check(str(prior[0])==device and prior[1]==fingerprint(data),409)
        return {"messageId":message}
    check(state in ("request","accepted"),403)
    if state=="request":
        check(r.owner==initiator and eligibility(c,r.owner,peer)!="unavailable",403)
        c.execute("SELECT 1 FROM mobster_dm_message WHERE conversation_id=%s",(conv,))
        check(not c.fetchone(),409,"request_pending")
    roster=directory(c,[r.owner,peer])
    check(device in roster and any(a==peer for a,_ in roster.values()),409,"device_roster_changed")
    targets=data["envelopes"]
    check(isinstance(targets,list) and len(targets)==len(roster)-1 and
          {uid(e["deviceId"]) for e in targets}==set(roster)-{device},409,"device_roster_changed")
    c.execute("""SELECT count(*) FROM mobster_dm_message WHERE sender_device=%s
      AND created_at>now()-interval '1 minute'""",(device,))
    check(c.fetchone()[0]<30,429)
    c.execute("INSERT INTO mobster_dm_message(message_id,conversation_id,sender_device,fingerprint) VALUES(%s,%s,%s,%s)",
              (message,conv,device,fingerprint(data)))
    for envelope in targets:
        target=uid(envelope["deviceId"])
        event=envelope["ciphertext"]
        check(event["sender_key"]==roster[device][1]["keys"]["curve25519:"+device]
              and roster[target][1]["keys"]["curve25519:"+target] in event["ciphertext"])
        c.execute("INSERT INTO mobster_dm_envelope(message_id,device_id,ciphertext) VALUES(%s,%s,%s)",
                  (message,target,cipher(event)))
    c.execute("UPDATE mobster_dm_conversation SET updated_at=clock_timestamp() WHERE conversation_id=%s",(conv,))
    c.execute("SELECT mobster_realtime_emit(%s,'notifications')",(peer,))
    return {"messageId":message}


def transfers(c,r,device):
    check(enabled("DM_HISTORY_TRANSFER"),503)
    roster=directory(c,[r.owner])
    check(device in roster,403)
    if r.path=="dm/transfers" and r.method=="POST":
        target=uid(r.body("destination")["destination"])
        check(device!=target and target in roster,403)
        c.execute("SELECT count(*) FROM mobster_dm_transfer WHERE source=ANY(%s::uuid[]) AND expires_at>now()",
                  (list(roster),))
        check(c.fetchone()[0]==0,409)
        key=uuid.uuid4()
        c.execute("INSERT INTO mobster_dm_transfer(transfer_id,source,destination) VALUES(%s,%s,%s)",(key,device,target))
        return {"transferId":key}
    key=uid(r.route[2])
    c.execute("""SELECT source,destination,acknowledged FROM mobster_dm_transfer WHERE transfer_id=%s
        AND expires_at>now() AND %s IN (source,destination) FOR UPDATE""",(key,device))
    row=c.fetchone()
    check(row and all(str(i) in roster for i in row[:2]),404)
    source,dest,ack=str(row[0]),str(row[1]),row[2]
    if len(r.route)==3 and r.method=="DELETE":
        c.execute("DELETE FROM mobster_dm_transfer WHERE transfer_id=%s",(key,))
    elif r.route[3:]==["ack"] and r.method=="POST" and device==dest:
        page=r.body("page")["page"]
        check(page==ack+1,409)
        c.execute("DELETE FROM mobster_dm_transfer_page WHERE transfer_id=%s AND page=%s",(key,page))
        check(c.rowcount,409)
        c.execute("UPDATE mobster_dm_transfer SET acknowledged=%s WHERE transfer_id=%s",(page,key))
    elif r.route[3]=="pages":
        page=int(r.route[4])
        check(ack<page<=ack+256,409)
        if device==source and r.method=="PUT":
            value=r.body("ciphertext")["ciphertext"]
            check(roster[dest][1]["keys"]["curve25519:"+dest] in value["ciphertext"])
            c.execute("""INSERT INTO mobster_dm_transfer_page VALUES(%s,%s,%s)
                ON CONFLICT DO NOTHING""",(key,page,cipher(value,65536)))
        elif device==dest and r.method=="GET":
            c.execute("SELECT ciphertext FROM mobster_dm_transfer_page WHERE transfer_id=%s AND page=%s",(key,page))
            found=c.fetchone()
            check(found,404)
            return {"ciphertext":json.loads(found[0])}
        else:
            raise Problem()
    else:
        raise Problem()
    return {"ok":True}


def handle(c,r):
    path,method,owner=r.route,r.method,r.owner
    if path[1]=="devices":
        return devices(c,r)
    if path[1]=="verification":
        return verification(c,r)
    device=verified(c,r)
    if path[1]=="transfers":
        return transfers(c,r,device)
    if path[1]=="eligibility" and method=="GET":
        return {"permission":eligibility(c,owner,uid(path[2]))}
    if r.path=="dm/keys/upload" and method=="POST":
        return keys(c,r,device,r.body("one_time_keys"))
    if r.path in ("dm/keys/query","dm/keys/claim") and method=="POST":
        data=r.body("peerId","devices")
        peer=uid(data["peerId"])
        check(peer==owner or eligibility(c,owner,peer)!="unavailable",404)
        users=sorted({owner,peer})
        roster=directory(c,users)
        if path[2]=="query":
            return query(c,users,roster,owner)
        result={}
        for dest in set(map(uid,data["devices"])):
            check(dest in roster,404)
            c.execute("""UPDATE mobster_dm_one_time_key SET claimed_at=now() WHERE device_id=%s AND key_id=(
              SELECT key_id FROM mobster_dm_one_time_key WHERE device_id=%s AND claimed_at IS NULL
                ORDER BY key_id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING key_id,public_key""",(dest,dest))
            key=c.fetchone()
            if key:
                result.setdefault(mx(roster[dest][0]),{})[dest]={key[0]:key[1]}
        return {"one_time_keys":result}
    if r.path=="dm/ack" and method=="POST":
        ids=list(map(uid,r.body("messageIds")["messageIds"]))
        check(len(ids)<=50)
        c.execute("DELETE FROM mobster_dm_envelope WHERE device_id=%s AND message_id=ANY(%s::uuid[])",(device,ids))
        return {"acknowledged":c.rowcount}
    if r.path=="dm/sync" and method=="GET":
        c.execute("""SELECT e.message_id,m.conversation_id,d.account_id,e.ciphertext
            FROM mobster_dm_envelope e JOIN mobster_dm_message m USING(message_id)
            JOIN mobster_dm_conversation t USING(conversation_id) JOIN mobster_dm_device d ON d.device_id=m.sender_device
            WHERE e.device_id=%s AND m.expires_at>now() AND t.state IN ('accepted','request')
            AND (t.state='accepted' OR t.created_at>now()-interval '7 days')
            AND mobster_audience(d.account_id,CASE WHEN d.account_id=low_id THEN high_id ELSE low_id END,'signed_in')
            ORDER BY e.seq LIMIT 10""",(device,))
        return {"items":[dict(messageId=i,conversationId=t,sender=mx(a),ciphertext=json.loads(b))
                         for i,t,a,b in c.fetchall()]}
    if r.path in ("dm/conversations","dm/requests") and method=="GET":
        return r.page(c,"""SELECT conversation_id,a.account_id,a.username,t.state FROM mobster_dm_conversation t
          JOIN fluxhub_account a ON a.account_id=CASE WHEN low_id=%s THEN high_id ELSE low_id END
          WHERE %s IN (low_id,high_id) AND t.state=%s AND (t.state='accepted' OR
          (initiator<>%s AND t.created_at>now()-interval '7 days' AND EXISTS(
            SELECT FROM mobster_dm_message m WHERE m.conversation_id=t.conversation_id)))
          AND mobster_audience(a.account_id,%s,'signed_in') ORDER BY updated_at DESC,conversation_id""",
          (owner,owner,"request" if path[1]=="requests" else "accepted",owner,owner),
          lambda i,p,n,s:dict(conversationId=i,peerId=p,username=n,state=s))
    if r.path=="dm/conversations" and method=="POST":
        return conversation(c,r,uid(r.body("peerId")["peerId"]))
    if path[1]=="conversations" and method=="POST" and len(path)==4:
        conv=uid(path[2])
        c.execute("""SELECT CASE WHEN low_id=%s THEN high_id ELSE low_id END FROM mobster_dm_conversation
          WHERE conversation_id=%s AND %s IN (low_id,high_id)""",(owner,conv,owner))
        row=c.fetchone()
        check(row,404)
        peer=str(row[0])
        pair_lock(c,owner,peer)
        c.execute("""SELECT state,initiator,mobster_audience(%s,%s,'signed_in') FROM mobster_dm_conversation
         WHERE conversation_id=%s AND (state<>'request' OR created_at>now()-interval '7 days') FOR UPDATE""",
          (owner,peer,conv))
        row=c.fetchone()
        check(row,404)
        state,initiator,allowed=row
        if path[3]=="messages":
            check(allowed,403)
            return send(c,r,conv,device,peer,state,str(initiator))
        check(path[3] in ("accept","decline","revoke"))
        if path[3]!="revoke":
            check(state=="request" and owner!=str(initiator),403)
        if path[3]=="accept":
            check(eligibility(c,peer,owner)!="unavailable",403)
        new_state={"accept":"accepted","decline":"declined","revoke":"revoked"}[path[3]]
        if new_state!="accepted":
            c.execute("DELETE FROM mobster_dm_message WHERE conversation_id=%s",(conv,))
        c.execute("UPDATE mobster_dm_conversation SET state=%s,updated_at=now() WHERE conversation_id=%s",(new_state,conv))
        return {"state":new_state}
    raise Problem()

def query(c,users,roster,owner):
    result={"device_keys":{mx(user):{i:b for i,(a,b) in roster.items() if a==user} for user in users}}
    c.execute("SELECT account_id,signing_bundle FROM mobster_dm_identity WHERE account_id=ANY(%s::uuid[])",(users,))
    for account,bundle in c.fetchall():
        for key,value in (bundle or {}).items():
            if key!="user_signing_keys" or str(account)==owner:
                result.setdefault(key,{})[mx(account)]=value
    return result


def verification(c,r):
    check(enabled("DM_DEVICE_LINKING"),503)
    c.execute("""SELECT device_id,public_bundle,session_id=%s FROM mobster_dm_device
        WHERE account_id=%s AND state IN ('verified','pending')""",(r.session,r.owner))
    rows=c.fetchall()
    source=next((str(k) for k,_,mine in rows if mine),None)
    check(source,403)
    roster={str(k):(r.owner,b) for k,b,_ in rows}
    if r.path=="dm/verification/directory" and r.method=="GET":
        return query(c,[r.owner],roster,r.owner)
    if r.path=="dm/verification/events" and r.method=="GET":
        c.execute("""SELECT id,event_type,content FROM mobster_dm_verification_event WHERE
         destination=%s AND expires_at>now() ORDER BY id LIMIT 20""",(source,))
        return {"items":[{"id":i,"type":kind,"sender":mx(r.owner),"content":body} for i,kind,body in c.fetchall()]}
    if r.path=="dm/verification/events" and r.method=="POST":
        data=r.body("destination","type","content")
        dest=uid(data["destination"])
        kind=data["type"]
        check(dest!=source and dest in roster and kind in {"m.key.verification."+v for v in
              ("request","ready","start","accept","key","mac","done","cancel")})
        check(len(json.dumps(data["content"]))<4096 and data["content"].get("from_device",source)==source)
        c.execute("SELECT count(*) FROM mobster_dm_verification_event WHERE source=%s AND expires_at>now()",(source,))
        check(c.fetchone()[0]<40,429)
        c.execute("INSERT INTO mobster_dm_verification_event(source,destination,event_type,content) VALUES(%s,%s,%s,%s)",
                  (source,dest,kind,Jsonb(data["content"])))
        return {"sent":True}
    if r.path=="dm/verification/ack" and r.method=="POST":
        c.execute("DELETE FROM mobster_dm_verification_event WHERE destination=%s AND id=ANY(%s::bigint[])",
                  (source,r.body("ids")["ids"]))
        return {"acknowledged":True}
    raise Problem()
