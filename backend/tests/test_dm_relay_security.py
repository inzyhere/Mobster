"""Unit-level Matrix key/authorization and transfer checks; disposable DB below."""
import base64
import copy
import io
import hashlib
import json
import os
import uuid
import unittest
from unittest.mock import Mock, patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.mobster import dm_relay as dm
from backend.mobster.ephemeral_api import Problem, dm_messaging_enabled, dm_pilot_accounts


def b64(v):
    return base64.b64encode(v).decode().rstrip("=")


def public(k):
    return b64(k.public_key().public_bytes_raw())


def canonical(value):
    # Construct independent expected canonical representation for fixtures.
    return json.dumps({k:v for k,v in value.items() if k not in ("unsigned","signatures")},
                      ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()


def sign(obj, owner, key_id, private):
    obj.setdefault("signatures",{}).setdefault(dm.mx(owner),{})[key_id]=b64(private.sign(canonical(obj)))
    return obj


def fixture(owner, device):
    master,self_key,user_key,device_key=(Ed25519PrivateKey.generate() for _ in range(4))
    def cross(key, usage):
        return {"user_id":dm.mx(owner),"usage":[usage],"keys":{"ed25519:"+public(key):public(key)}}
    def signed(key, usage):
        return sign(cross(key,usage),owner,"ed25519:"+public(master),master)
    identity={"master_keys":cross(master,"master"),"self_signing_keys":signed(self_key,"self_signing"),
              "user_signing_keys":signed(user_key,"user_signing")}
    bundle={"user_id":dm.mx(owner),"device_id":device,
            "keys":{"ed25519:"+device:public(device_key),"curve25519:"+device:b64(os.urandom(32))},
            "algorithms":["m.olm.v1.curve25519-aes-sha2"]}
    sign(bundle,owner,"ed25519:"+device,device_key)
    sign(bundle,owner,"ed25519:"+public(self_key),self_key)
    return identity,bundle,device_key


class MatrixKeyValidation(unittest.TestCase):
    def setUp(self):
        self.owner=str(uuid.uuid4())
        self.device=str(uuid.uuid4())
        self.identity,self.bundle,self.device_key=fixture(self.owner,self.device)

    def test_valid_chain_and_canonical_json(self):
        dm._device_bundle(self.bundle,self.owner,self.device)
        dm._verify_identity(self.identity,self.owner,self.device,self.bundle)
        dm._verify_linked_bundle(self.bundle,self.owner,self.device,self.identity)
        self.assertEqual(dm._matrix_canonical({"z":"é","a":"\u001f","signatures":{}}),
                         b'{"a":"\\u001f","z":"\xc3\xa9"}')
        with self.assertRaises(Problem):
            dm._matrix_canonical({"float":0.5})

    def test_reject_changed_curve25519_and_forged_self_signature(self):
        tampered=copy.deepcopy(self.bundle)
        tampered["keys"]["curve25519:"+self.device]=b64(os.urandom(32))
        with self.assertRaises(Problem):
            dm._device_bundle(tampered,self.owner,self.device)
        tampered=copy.deepcopy(self.bundle)
        fake=Ed25519PrivateKey.generate()
        original_key=next(iter(self.identity["self_signing_keys"]["keys"]))
        sign(tampered,self.owner,original_key,fake)
        with self.assertRaises(Problem):
            dm._verify_linked_bundle(tampered,self.owner,self.device,self.identity)

    def test_reject_replacement_self_key_not_signed_by_master(self):
        tampered=copy.deepcopy(self.identity)
        replacement=Ed25519PrivateKey.generate()
        new=public(replacement)
        tampered["self_signing_keys"]["keys"]={"ed25519:"+new:new}
        with self.assertRaises(Problem):
            dm._verify_identity(tampered,self.owner,self.device,self.bundle)

    def test_one_time_key_requires_device_signature(self):
        c=Mock()
        c.fetchone.side_effect=[(self.bundle,),(1,)]
        req=Mock(owner=self.owner)
        key={"key":b64(os.urandom(32))}
        sign(key,self.owner,"ed25519:"+self.device,self.device_key)
        self.assertEqual(dm.keys(c,req,self.device,{"one_time_keys":{"signed_curve25519:1":key}}),
                         {"one_time_key_counts":{"signed_curve25519":1}})
        key["key"]=b64(os.urandom(32))
        c=Mock()
        c.fetchone.return_value=(self.bundle,)
        with self.assertRaises(Problem):
            dm.keys(c,req,self.device,{"one_time_keys":{"signed_curve25519:2":key}})

    def test_relay_only_accepts_olm_container_and_valid_key_sizes(self):
        event={"algorithm":"m.olm.v1.curve25519-aes-sha2","sender_key":b64(os.urandom(32)),
               "ciphertext":{b64(os.urandom(32)):{"body":b64(os.urandom(32)),"type":0}}}
        self.assertEqual(json.loads(dm.cipher(event)),event)
        for extra in ("text","preview","storySegmentId"):
            with self.assertRaises(Problem):
                dm.cipher(dict(event,**{extra:"private data"}))
        with self.assertRaises(Problem):
            dm.cipher(dict(event,sender_key="plaintext"))
        inner=next(iter(event["ciphertext"].values()))
        inner["type"]=True
        with self.assertRaises(Problem):
            dm.cipher(event)


class PermissionPolicy(unittest.TestCase):
    def test_recipient_policy(self):
        a,b=str(uuid.uuid4()),str(uuid.uuid4())
        for row,expected in [
            (None,"unavailable"),((True,"public",False,False),"request"),
            ((True,"public",True,True),"inbox"),((False,"public",True,True),"inbox"),
            ((False,"public",False,True),"unavailable"),((True,"private",False,True),"unavailable"),
            ((True,"private",True,False),"request"),((False,"private",True,False),"unavailable"),
            ((True,"private",True,True),"inbox")]:
            c=Mock()
            c.fetchone.return_value=row
            self.assertEqual(dm.eligibility(c,a,b),expected)

    def test_transfer_rejects_invalid_page_index_before_writing(self):
        owner,source,dest,transfer=(str(uuid.uuid4()) for _ in range(4))
        req=Mock(owner=owner,path="dm/transfers/"+transfer+"/pages/256",method="PUT",
                 route=["dm","transfers",transfer,"pages","256"])
        c=Mock()
        c.fetchone.return_value=(source,dest,-1,None)
        with patch.object(dm,"enabled",return_value=True), patch.object(dm,"directory",return_value={source:(owner,{}),dest:(owner,{})}):
            with self.assertRaises(Problem):
                dm.transfers(c,req,source)
        self.assertEqual(c.execute.call_count,1)



class PilotAuthorization(unittest.TestCase):
    def setUp(self):
        self.a,self.b,self.c,self.outsider = [str(uuid.uuid4()) for _ in range(4)]
        self.env = {"MOBSTER_DM_ENABLED":"true","MOBSTER_DM_PILOT_ENABLED":"true",
                    "MOBSTER_DM_PILOT_ACCOUNTS":self.a+","+self.b}

    def test_pilot_is_two_or_three_explicit_accounts_and_not_a_reviewed_release(self):
        with patch.dict(os.environ,self.env,clear=True):
            self.assertEqual(dm_pilot_accounts(),{self.a,self.b})
            self.assertTrue(dm_messaging_enabled(self.a))
            self.assertTrue(dm_messaging_enabled(self.b))
            self.assertFalse(dm_messaging_enabled(self.outsider))
            self.assertFalse(dm_messaging_enabled())
            with patch.dict(os.environ,{"MOBSTER_DM_ENABLED":"false"}):
                self.assertFalse(dm_messaging_enabled(self.a))
            with patch.dict(os.environ,{"MOBSTER_DM_PILOT_ENABLED":"false"}):
                self.assertFalse(dm_messaging_enabled(self.a))
            for raw in ("",self.a,self.a+","+self.a,self.a+",invalid",
                        self.a+","+self.b+","+self.c+","+self.outsider):
                with patch.dict(os.environ,{"MOBSTER_DM_PILOT_ACCOUNTS":raw}):
                    self.assertFalse(dm_messaging_enabled(self.a))

            with patch.dict(os.environ,{"MOBSTER_DM_PILOT_ACCOUNTS":",".join((self.a,self.b,self.c))}):
                self.assertTrue(dm_messaging_enabled(self.c))
                self.assertFalse(dm_messaging_enabled(self.outsider))
                self.assertEqual(dm_pilot_accounts(),{self.a,self.b,self.c})

    def test_peer_guard_precedes_eligibility_and_key_queries(self):
        for method,path,body in [
            ("GET","dm/eligibility/"+self.outsider,{}),
            ("POST","dm/keys/query",{"peerId":self.outsider}),
            ("POST","dm/keys/claim",{"peerId":self.outsider}),
            ("POST","dm/conversations",{"peerId":self.outsider})]:
            c=Mock()
            r=Mock(owner=self.a,method=method,path=path,route=path.split("/"),
                   pilot_accounts=frozenset((self.a,self.b)))
            r.body.return_value=body
            with patch.object(dm,"verified",return_value=str(uuid.uuid4())):
                with self.assertRaises(Problem) as err:
                    dm.handle(c,r)
                self.assertEqual(err.exception.status,404)
                c.execute.assert_not_called()
        self.assertEqual(dm.pilot_peer(Mock(pilot_accounts={self.a,self.b}),self.b),self.b)

    def test_pilot_lists_sync_and_ack_include_counterparty_scope(self):
        for method,path in [("GET","dm/conversations"),("GET","dm/requests"),
                            ("GET","dm/sync"),("POST","dm/ack")]:
            c=Mock()
            c.fetchall.return_value=[]
            r=Mock(owner=self.a,method=method,path=path,route=path.split("/"),params={},
                   pilot_accounts=frozenset((self.a,self.b)))
            r.body.return_value={"messageIds":[str(uuid.uuid4())]}
            with patch.object(dm,"verified",return_value=str(uuid.uuid4())):
                dm.handle(c,r)
            call=r.page.call_args.args if path in ("dm/conversations","dm/requests") else c.execute.call_args.args
            query,args=call[1:3] if path in ("dm/conversations","dm/requests") else call
            self.assertIn("ANY(%s::uuid[])",query)
            self.assertIn(sorted([self.a,self.b]),args)

DSN=os.getenv("MOBSTER_EPHEMERAL_TEST_DATABASE_URL")


@unittest.skipUnless(DSN,"requires isolated disposable PostgreSQL")
class DMPostgres(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg.conninfo import conninfo_to_dict
        from backend.mobster.migrations import apply_migrations
        options=conninfo_to_dict(DSN)
        assert options["dbname"].startswith("ephemeral_") and options["host"].startswith("/")
        self.schema="dm_trial_"+uuid.uuid4().hex
        self.runtime_role="dm_runtime_"+uuid.uuid4().hex
        with psycopg.connect(DSN) as db:
            db.execute("CREATE SCHEMA "+self.schema)
            db.execute("CREATE ROLE "+self.runtime_role+" LOGIN NOBYPASSRLS NOSUPERUSER NOCREATEROLE")
        self.addCleanup(self.clean)
        self.db=psycopg.connect(DSN,options="-c search_path="+self.schema+",public")
        self.addCleanup(self.db.close)
        apply_migrations(self.db)
        self.db.execute("GRANT USAGE ON SCHEMA "+self.schema+" TO "+self.runtime_role)
        self.db.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA "+self.schema+" TO "+self.runtime_role)
        self.db.execute("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA "+self.schema+" TO "+self.runtime_role)
        self.db.execute("REVOKE INSERT,UPDATE,DELETE ON mobster_feature_activation FROM "+self.runtime_role)
        self.db.commit()

    def clean(self):
        import psycopg
        with psycopg.connect(DSN) as db:
            db.execute("DROP SCHEMA "+self.schema+" CASCADE")
            db.execute("DROP ROLE "+self.runtime_role)

    def test_wsgi_relay_inbox_requests_idempotency_and_block(self):
        from backend.mobster.http_api import FeedHttpApi
        import psycopg
        def db():
            return psycopg.connect(DSN,options="-c search_path="+self.schema+",public")
        self.enterContext(patch.dict(os.environ,{"MOBSTER_DM_ENABLED":"true","MOBSTER_DM_REVIEWED_ENABLED":"true"}))
        tokens={}
        bundles={}
        devices={}
        owners=[str(uuid.uuid4()) for _ in range(3)]
        with db() as con:
            for owner in owners:
                token=str(uuid.uuid4())
                session=str(uuid.uuid4())
                devices[owner]=str(uuid.uuid4())
                tokens[owner]=token
                bundles[owner]=fixture(owner,devices[owner])
                con.execute("INSERT INTO fluxhub_account(account_id,username) VALUES(%s,%s)",
                            (owner,"dm_"+uuid.UUID(owner).hex[:8]))
                con.execute("""INSERT INTO fluxhub_auth_session(session_id,account_id,access_token_sha256,access_expires_at,step_up_at)
                    VALUES(%s,%s,%s,now()+interval '1 hour',now())""",
                    (session,owner,hashlib.sha256(token.encode()).digest()))
        def runtime():
            return psycopg.connect(DSN,user=self.runtime_role,options="-c search_path="+self.schema+",public")
        api=FeedHttpApi(runtime,b"x"*32,lambda token:next((owner for owner,t in tokens.items() if t==token),None))
        def call(owner,path,method="GET",body=None,code=200,operation=None):
            raw=json.dumps(body or {}).encode()
            env={"PATH_INFO":"/dm/"+path,"REQUEST_METHOD":method,"wsgi.input":io.BytesIO(raw),
                 "CONTENT_LENGTH":str(len(raw)),"CONTENT_TYPE":"application/json",
                 "HTTP_AUTHORIZATION":"Bearer "+tokens[owner],
                 "HTTP_IDEMPOTENCY_KEY":operation or str(uuid.uuid4())}
            status=[]
            response=json.loads(b"".join(api(env,lambda value,headers:status.append(value))))
            self.assertEqual(int(status[0][:3]),code,(path,response))
            return response
        a,b,c=owners
        call(a,"sync",code=503)
        with db() as con:
            con.execute("UPDATE mobster_feature_activation SET enabled=true,change_ref='isolated dm test' WHERE feature='dm'")
        for owner in owners:
            identity,bundle,key=bundles[owner]
            payload={"deviceId":devices[owner],"device_keys":bundle,"identity":identity}
            self.assertEqual(call(owner,"devices","POST",payload)["state"],"verified")
        # Non-mutual public accounts get a one-message request.
        conv=call(a,"conversations","POST",{"peerId":b})
        self.assertEqual(conv["state"],"request")
        route="conversations/"+conv["conversationId"]
        message_id=str(uuid.uuid4())
        opaque={"algorithm":"m.olm.v1.curve25519-aes-sha2",
                "sender_key":bundles[a][1]["keys"]["curve25519:"+devices[a]],
                "ciphertext":{bundles[b][1]["keys"]["curve25519:"+devices[b]]:
                    {"body":b64(os.urandom(80)),"type":0}}}
        payload={"messageId":message_id,"envelopes":[{"deviceId":devices[b],"ciphertext":opaque}]}
        call(a,route+"/messages","POST",dict(payload,preview="plaintext"),code=400,operation=message_id)
        self.assertEqual(call(a,route+"/messages","POST",payload,operation=message_id)["messageId"],message_id)
        self.assertEqual(call(a,route+"/messages","POST",payload,operation=message_id)["messageId"],message_id)
        self.assertEqual(len(call(b,"requests")["items"]),1)
        self.assertEqual(call(c,"sync")["items"],[])
        items=call(b,"sync")["items"]
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]["ciphertext"],opaque)
        call(a,route+"/accept","POST",code=403)
        self.assertEqual(call(b,route+"/accept","POST")["state"],"accepted")
        call(b,"ack","POST",{"messageIds":[message_id]})
        self.assertEqual(call(b,"sync")["items"],[])
        # A later stricter privacy state must prevent new stranger requests.
        with db() as con:
            con.execute("INSERT INTO mobster_account_privacy(account_id,account_mode) VALUES(%s,'private')",(b,))
        self.assertEqual(call(c,"eligibility/"+b)["permission"],"unavailable")
        call(c,"conversations","POST",{"peerId":b},code=404)
        with db() as con:
            con.execute("INSERT INTO account_block(blocker_account_id,blocked_account_id) VALUES(%s,%s)",(b,a))
        self.assertEqual(call(a,"conversations")["items"],[])
        self.assertEqual(call(b,"conversations")["items"],[])
        with db() as con:
            con.execute("UPDATE mobster_feature_activation SET enabled=false,change_ref='isolated rollback' WHERE feature='dm'")
        call(a,"sync",code=503)

    def test_block_revokes_conversation_and_discards_ciphertext(self):
        a,b=sorted([uuid.uuid4(),uuid.uuid4()])
        conv,device,other_device,session,other_session,message=(uuid.uuid4() for _ in range(6))
        with self.db.cursor() as c:
            for owner,sess,dev in [(a,session,device),(b,other_session,other_device)]:
                c.execute("INSERT INTO fluxhub_account(account_id,username) VALUES(%s,%s)",
                          (owner,"dm_"+owner.hex[:8]))
                c.execute("""INSERT INTO fluxhub_auth_session(session_id,account_id,access_token_sha256,access_expires_at)
                    VALUES(%s,%s,%s,now()+interval '1 hour')""",(sess,owner,os.urandom(32)))
                c.execute("""INSERT INTO mobster_dm_device(device_id,account_id,session_id,public_bundle,state)
                    VALUES(%s,%s,%s,'{}','verified')""",(dev,owner,sess))
            c.execute("""INSERT INTO mobster_dm_conversation(conversation_id,low_id,high_id,initiator,state)
                VALUES(%s,%s,%s,%s,'accepted')""",(conv,a,b,a))
            c.execute("INSERT INTO mobster_dm_message(message_id,conversation_id,sender_device,fingerprint) VALUES(%s,%s,%s,%s)",
                      (message,conv,device,os.urandom(32)))
            c.execute("INSERT INTO mobster_dm_envelope(message_id,device_id,ciphertext) VALUES(%s,%s,%s)",
                      (message,other_device,b"dummy opaque fixture"))
            c.execute("INSERT INTO account_block(blocker_account_id,blocked_account_id) VALUES(%s,%s)",(b,a))
            c.execute("SELECT state FROM mobster_dm_conversation WHERE conversation_id=%s",(conv,))
            self.assertEqual(c.fetchone()[0],"revoked")
            c.execute("SELECT count(*) FROM mobster_dm_envelope WHERE message_id=%s",(message,))
            self.assertEqual(c.fetchone()[0],0)
            c.execute("DELETE FROM account_block WHERE blocker_account_id=%s AND blocked_account_id=%s",(b,a))
            c.execute("SELECT state FROM mobster_dm_conversation WHERE conversation_id=%s",(conv,))
            self.assertEqual(c.fetchone()[0],"revoked")


if __name__=="__main__":
    unittest.main()
