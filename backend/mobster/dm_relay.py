"""Personal to-device relay. Never decrypt, log, index or push message bodies."""
import base64
import binascii
import json
import uuid
from psycopg.types.json import Jsonb
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from .ephemeral_api import Problem, check, current_session, fingerprint, pair_lock, uid, enabled

ACTIVE=""" FROM mobster_dm_device d JOIN fluxhub_auth_session s USING(session_id)
 JOIN fluxhub_account a ON a.account_id=d.account_id WHERE a.account_status='active'
 AND s.revoked_at IS NULL AND s.account_id=d.account_id AND d.state='verified'
 AND (s.access_expires_at>now() OR EXISTS(SELECT FROM fluxhub_auth_refresh_token f
   WHERE f.session_id=s.session_id AND f.consumed_at IS NULL AND f.revoked_at IS NULL AND f.expires_at>now()))"""


def mx(owner):
    return "@"+str(owner)+":mobster.online"


def _matrix_bytes(value, length):
    """Decode Matrix unpadded standard-base64 canonical public keys/signatures."""
    check(type(value) is str and "=" not in value)
    try:
        raw = base64.b64decode(value + "=" * (-len(value) % 4), validate=True)
    except (binascii.Error, ValueError):
        raise Problem(400,"invalid_key_encoding") from None
    check(len(raw) == length and base64.b64encode(raw).decode().rstrip("=") == value)
    return raw


def _matrix_canonical(value):
    # Matrix signing JSON excludes unsigned/signatures and uses canonical JSON.
    # Crypto verification is delegated to cryptography's Ed25519 primitive.
    check(type(value) is dict)
    canonical = {k: v for k, v in value.items() if k not in ("unsigned", "signatures")}
    def valid(v):
        if type(v) is int:
            return -(2**53)+1 <= v <= 2**53-1
        if type(v) in (str, bool) or v is None:
            return True
        if type(v) is dict:
            return all(type(k) is str and valid(x) for k, x in v.items())
        return type(v) is list and all(valid(x) for x in v)
    check(valid(canonical))
    return json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _verify_matrix_signature(value, user, key_id, public):
    signature = value["signatures"][user][key_id]
    try:
        Ed25519PublicKey.from_public_bytes(_matrix_bytes(public, 32)).verify(
            _matrix_bytes(signature, 64), _matrix_canonical(value))
    except InvalidSignature:
        raise Problem(400, "invalid_signature") from None


def _device_bundle(bundle, owner, device):
    check(type(bundle) is dict and set(bundle) <= {"user_id","device_id","algorithms","keys","signatures","unsigned"}
          and len(json.dumps(bundle))<8192)
    check(bundle["device_id"]==device and bundle["user_id"]==mx(owner))
    check("m.olm.v1.curve25519-aes-sha2" in bundle["algorithms"])
    keys=bundle["keys"]
    check(type(keys) is dict and set(keys)=={"ed25519:"+device,"curve25519:"+device})
    _matrix_bytes(keys["curve25519:"+device],32)
    _verify_matrix_signature(bundle,mx(owner),"ed25519:"+device,keys["ed25519:"+device])


def _cross_key(value, owner, usage):
    check(type(value) is dict and set(value) <= {"user_id","usage","keys","signatures","unsigned"}
          and len(json.dumps(value))<4096)
    check(value["user_id"]==mx(owner) and value["usage"]==[usage] and len(value["keys"])==1)
    key_id, public=next(iter(value["keys"].items()))
    check(key_id=="ed25519:"+public)
    _matrix_bytes(public,32)
    return key_id,public


def _verify_identity(identity, owner, device, bundle):
    check(type(identity) is dict and set(identity)=={"master_keys","self_signing_keys","user_signing_keys"})
    master_id,master=_cross_key(identity["master_keys"],owner,"master")
    self_id,self_key=_cross_key(identity["self_signing_keys"],owner,"self_signing")
    user_id,_=_cross_key(identity["user_signing_keys"],owner,"user_signing")
    check(len({master_id,self_id,user_id,"ed25519:"+device})==4)
    for key in ("self_signing_keys","user_signing_keys"):
        _verify_matrix_signature(identity[key],mx(owner),master_id,master)
    _verify_matrix_signature(bundle,mx(owner),self_id,self_key)


def _verify_linked_bundle(bundle, owner, device, identity):
    _device_bundle(bundle,owner,device)
    self_id,self_key=_cross_key(identity["self_signing_keys"],owner,"self_signing")
    _verify_matrix_signature(bundle,mx(owner),self_id,self_key)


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
    c.execute("SELECT public_bundle FROM mobster_dm_device WHERE device_id=%s AND state<>'revoked' FOR UPDATE",(device,))
    row=c.fetchone()
    check(row,403,"unverified_device")
    public=row[0]["keys"]["ed25519:"+device]
    for key,value in otks.items():
        check(key.startswith("signed_curve25519:") and len(key)<128 and isinstance(value,dict)
              and set(value)=={"key","signatures"} and len(json.dumps(value))<=1500)
        _matrix_bytes(value["key"],32)
        _verify_matrix_signature(value,mx(r.owner),"ed25519:"+device,public)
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
        items=[dict(deviceId=i,state=s,current=mine) for i,s,mine in c.fetchall()]
        c.execute("SELECT EXISTS(SELECT FROM mobster_dm_identity WHERE account_id=%s)",(owner,))
        return {"items":items,"identityInitialized":c.fetchone()[0],
                "historyTransferEnabled":enabled("DM_HISTORY_TRANSFER"),"deviceLinkingEnabled":enabled("DM_DEVICE_LINKING")}
    current_session(c,owner,r.token,confirm=True)
    c.execute("SELECT account_id FROM fluxhub_account WHERE account_id=%s FOR UPDATE",(owner,))
    if method=="POST" and len(path)==2:
        body=r.body("deviceId","device_keys","one_time_keys","identity")
        device=uid(body["deviceId"])
        bundle=body["device_keys"]
        _device_bundle(bundle,owner,device)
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
                _verify_identity(identity,owner,device,bundle)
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
        c.execute("SELECT signing_bundle FROM mobster_dm_identity WHERE account_id=%s",(owner,))
        identity=c.fetchone()
        check(identity and identity[0],403,"missing_identity")
        _verify_linked_bundle(bundle,owner,key,identity[0])
        c.execute("""UPDATE mobster_dm_device SET state='verified',public_bundle=%s
            WHERE device_id=%s AND account_id=%s AND state='pending'
              AND (public_bundle-'signatures'-'unsigned')=(%s::jsonb-'signatures'-'unsigned')""",
            (Jsonb(bundle),key,owner,Jsonb(bundle)))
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
    _matrix_bytes(value["sender_key"],32)
    target,obj=next(iter(value["ciphertext"].items()))
    _matrix_bytes(target,32)
    check(type(obj) is dict and set(obj)=={"body","type"} and type(obj["type"]) is int
          and obj["type"] in (0,1) and type(obj["body"]) is str and len(obj["body"])>16)
    check(len(obj["body"])<=maximum)
    try:
        base64.b64decode(obj["body"]+"="*(-len(obj["body"])%4),validate=True)
    except (binascii.Error,ValueError):
        raise Problem(400,"invalid_ciphertext") from None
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
        check(type(envelope) is dict and set(envelope)=={"deviceId","ciphertext"})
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
    if r.path=="dm/transfers" and r.method=="GET":
        c.execute("""SELECT transfer_id,source,destination,acknowledged,page_count
            FROM mobster_dm_transfer WHERE %s IN (source,destination) AND expires_at>now()
            ORDER BY expires_at""",(device,))
        return {"items":[dict(transferId=i,source=s,destination=d,acknowledged=a,pageCount=n)
            for i,s,d,a,n in c.fetchall() if str(s) in roster and str(d) in roster]}
    if r.path=="dm/transfers" and r.method=="POST":
        current_session(c,r.owner,r.token,confirm=True)
        target=uid(r.body("destination")["destination"])
        check(device!=target and target in roster,403)
        # Serialize creation for the account, including concurrent linked devices.
        c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",("mobster:dm-transfer:"+r.owner,))
        c.execute("""SELECT transfer_id,source,destination FROM mobster_dm_transfer
            WHERE source=ANY(%s::uuid[]) AND expires_at>now()""",(list(roster),))
        found=c.fetchone()
        if found:
            check(str(found[1])==device and str(found[2])==target,409)
            return {"transferId":found[0]}
        key=uuid.uuid4()
        c.execute("INSERT INTO mobster_dm_transfer(transfer_id,source,destination) VALUES(%s,%s,%s)",(key,device,target))
        return {"transferId":key}
    key=uid(r.route[2])
    c.execute("""SELECT source,destination,acknowledged,page_count FROM mobster_dm_transfer WHERE transfer_id=%s
        AND expires_at>now() AND %s IN (source,destination) FOR UPDATE""",(key,device))
    row=c.fetchone()
    check(row and all(str(i) in roster for i in row[:2]),404)
    source,dest,ack,count=str(row[0]),str(row[1]),row[2],row[3]
    if len(r.route)==3 and r.method=="DELETE":
        c.execute("DELETE FROM mobster_dm_transfer WHERE transfer_id=%s",(key,))
    elif r.route[3:]==["finish"] and r.method=="POST" and device==source:
        pages=r.body("pageCount")["pageCount"]
        check(type(pages) is int and 0<=pages<=256 and (count is None or count==pages),409)
        c.execute("SELECT count(*) FROM mobster_dm_transfer_page WHERE transfer_id=%s",(key,))
        check(pages==ack+1+c.fetchone()[0],409)
        c.execute("UPDATE mobster_dm_transfer SET page_count=%s WHERE transfer_id=%s",(pages,key))
    elif r.route[3:]==["ack"] and r.method=="POST" and device==dest:
        page=r.body("page")["page"]
        check(type(page) is int and 0<=page<256)
        if page==ack:
            return {"ok":True}
        check(page==ack+1,409)
        c.execute("DELETE FROM mobster_dm_transfer_page WHERE transfer_id=%s AND page=%s",(key,page))
        check(c.rowcount,409)
        c.execute("UPDATE mobster_dm_transfer SET acknowledged=%s WHERE transfer_id=%s",(page,key))
    elif len(r.route)==5 and r.route[3]=="pages":
        page=int(r.route[4])
        check(0<=page<256,409)
        if device==source and r.method=="PUT":
            value=r.body("ciphertext")["ciphertext"]
            check(value["sender_key"]==roster[source][1]["keys"]["curve25519:"+source]
                and roster[dest][1]["keys"]["curve25519:"+dest] in value["ciphertext"])
            payload=cipher(value,65536)
            if page<=ack:
                return {"ok":True}
            c.execute("SELECT ciphertext FROM mobster_dm_transfer_page WHERE transfer_id=%s AND page=%s",(key,page))
            existing=c.fetchone()
            if existing:
                check(existing[0]==payload,409,"transfer_page_changed")
                return {"ok":True}
            check(count is None,409)
            c.execute("SELECT coalesce(max(page),%s) FROM mobster_dm_transfer_page WHERE transfer_id=%s",(ack,key))
            check(page==c.fetchone()[0]+1,409)
            c.execute("INSERT INTO mobster_dm_transfer_page VALUES(%s,%s,%s)",(key,page,payload))
        elif device==dest and r.method=="GET":
            check(page==ack+1,409)
            c.execute("SELECT ciphertext FROM mobster_dm_transfer_page WHERE transfer_id=%s AND page=%s",(key,page))
            found=c.fetchone()
            check(found,404)
            return {"ciphertext":json.loads(found[0])}
        else:
            raise Problem()
    else:
        raise Problem()
    return {"ok":True}


def pilot_peer(r, peer):
    """Never return data for peers outside an explicitly admitted pilot pair."""
    accounts = getattr(r, "pilot_accounts", frozenset())
    check(not accounts or peer in accounts, 404, "unavailable")
    return peer


def handle(c,r):
    path,method,owner=r.route,r.method,r.owner
    pilot_accounts=sorted(getattr(r,"pilot_accounts",())) or None
    if len(path)<2:
        raise Problem()
    if path[1]=="devices":
        return devices(c,r)
    if path[1]=="verification":
        return verification(c,r)
    device=verified(c,r)
    if path[1]=="transfers":
        return transfers(c,r,device)
    if path[1]=="eligibility" and method=="GET":
        return {"permission":eligibility(c,owner,pilot_peer(r,uid(path[2])))}
    if r.path=="dm/keys/upload" and method=="POST":
        return keys(c,r,device,r.body("one_time_keys"))
    if r.path in ("dm/keys/query","dm/keys/claim") and method=="POST":
        data=r.body("peerId","devices")
        peer=pilot_peer(r,uid(data["peerId"]))
        if peer!=owner:
            pair_lock(c,owner,peer)
            c.execute("""SELECT EXISTS(SELECT FROM mobster_dm_conversation t WHERE
               t.low_id=least(%s::uuid,%s::uuid) AND t.high_id=greatest(%s::uuid,%s::uuid)
               AND ((t.state='accepted') OR (t.state='request' AND t.initiator=%s
                 AND t.created_at>now()-interval '7 days')))
               AND mobster_audience(%s,%s,'signed_in')""",(owner,peer,owner,peer,peer,peer,owner))
            receiving=c.fetchone()[0]
            check(receiving or eligibility(c,owner,peer)!="unavailable",404)
        users=sorted({owner,peer})
        roster=directory(c,users)
        if path[2]=="query":
            return query(c,users,roster,owner)
        result={}
        check(type(data["devices"]) is list and len(data["devices"])<=8)
        # Limit one-time key exhaustion by each authenticated device, across
        # all target accounts, and serialize concurrent claims by that device.
        c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",("mobster:dm-key-claim:"+device,))
        c.execute("""SELECT count(*) FROM mobster_dm_one_time_key WHERE claimed_by_device=%s
          AND claimed_at>now()-interval '1 hour'""",(device,))
        check(c.fetchone()[0]+len(data["devices"])<=100,429,"key_claim_limit")
        for dest in set(map(uid,data["devices"])):
            check(dest in roster,404)
            c.execute("""UPDATE mobster_dm_one_time_key SET claimed_at=now(),claimed_by_device=%s WHERE device_id=%s AND key_id=(
              SELECT key_id FROM mobster_dm_one_time_key WHERE device_id=%s AND claimed_at IS NULL
                ORDER BY key_id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING key_id,public_key""",(device,dest,dest))
            key=c.fetchone()
            if key:
                result.setdefault(mx(roster[dest][0]),{})[dest]={key[0]:key[1]}
        return {"one_time_keys":result}
    if r.path=="dm/ack" and method=="POST":
        ids=list(map(uid,r.body("messageIds")["messageIds"]))
        check(len(ids)<=50)
        c.execute("""DELETE FROM mobster_dm_envelope e USING mobster_dm_message m, mobster_dm_conversation t
          WHERE e.message_id=m.message_id AND m.conversation_id=t.conversation_id
          AND e.device_id=%s AND e.message_id=ANY(%s::uuid[])
          AND (%s::uuid[] IS NULL OR (t.low_id=ANY(%s::uuid[]) AND t.high_id=ANY(%s::uuid[])))""",
          (device,ids,pilot_accounts,pilot_accounts,pilot_accounts))
        return {"acknowledged":c.rowcount}
    if r.path=="dm/sync" and method=="GET":
        after=int(r.params.get("after",["0"])[0])
        check(0<=after<2**63)
        c.execute("""SELECT e.message_id,m.conversation_id,d.account_id,e.ciphertext,e.seq
            FROM mobster_dm_envelope e JOIN mobster_dm_message m USING(message_id)
            JOIN mobster_dm_conversation t USING(conversation_id) JOIN mobster_dm_device d ON d.device_id=m.sender_device
            WHERE e.device_id=%s AND e.seq>%s
            AND (%s::uuid[] IS NULL OR (t.low_id=ANY(%s::uuid[]) AND t.high_id=ANY(%s::uuid[]))) AND m.expires_at>now() AND t.state IN ('accepted','request')
            AND (t.state='accepted' OR t.created_at>now()-interval '7 days')
            AND mobster_audience(d.account_id,CASE WHEN d.account_id=low_id THEN high_id ELSE low_id END,'signed_in')
            ORDER BY e.seq LIMIT 10""",(device,after,
                pilot_accounts,pilot_accounts,pilot_accounts))
        return {"items":[dict(messageId=i,conversationId=t,sender=mx(a),ciphertext=json.loads(b),seq=seq)
                         for i,t,a,b,seq in c.fetchall()]}
    if r.path in ("dm/conversations","dm/requests") and method=="GET":
        return r.page(c,"""SELECT conversation_id,a.account_id,a.username,t.state FROM mobster_dm_conversation t
          JOIN fluxhub_account a ON a.account_id=CASE WHEN low_id=%s THEN high_id ELSE low_id END
          WHERE %s IN (low_id,high_id)
          AND (%s::uuid[] IS NULL OR a.account_id=ANY(%s::uuid[]))
          AND t.state=%s AND (t.state='accepted' OR
          (initiator<>%s AND t.created_at>now()-interval '7 days' AND EXISTS(
            SELECT FROM mobster_dm_message m WHERE m.conversation_id=t.conversation_id)))
          AND mobster_audience(a.account_id,%s,'signed_in') ORDER BY t.updated_at DESC,t.conversation_id""",
          (owner,owner,pilot_accounts,pilot_accounts,
           "request" if path[1]=="requests" else "accepted",owner,owner),
          lambda i,p,n,s:dict(conversationId=i,peerId=p,username=n,state=s))
    if r.path=="dm/conversations" and method=="POST":
        return conversation(c,r,pilot_peer(r,uid(r.body("peerId")["peerId"])))
    if path[1]=="conversations" and method=="POST" and len(path)==4:
        conv=uid(path[2])
        c.execute("""SELECT CASE WHEN low_id=%s THEN high_id ELSE low_id END FROM mobster_dm_conversation
          WHERE conversation_id=%s AND %s IN (low_id,high_id)""",(owner,conv,owner))
        row=c.fetchone()
        check(row,404)
        peer=pilot_peer(r,str(row[0]))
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
    c.execute("""SELECT d.device_id,d.public_bundle,d.session_id=%s FROM mobster_dm_device d
        JOIN fluxhub_auth_session s USING(session_id) WHERE d.account_id=%s
        AND d.account_id=s.account_id AND s.revoked_at IS NULL AND d.state IN ('verified','pending')""",(r.session,r.owner))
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
        ids=r.body("ids")["ids"]
        check(type(ids) is list and len(ids)<=20 and all(type(i) is int and i>0 for i in ids))
        c.execute("DELETE FROM mobster_dm_verification_event WHERE destination=%s AND id=ANY(%s::bigint[])",
                  (source,ids))
        return {"acknowledged":True}
    raise Problem()
