"""Real WSGI, PostgreSQL row-level access, budget and revocation regression.

Only disposable local PostgreSQL, generated fixture bytes and a simulated S3
origin. No credentials or data from any real Mobster account.
"""
import hashlib
import io
import json
import os
import unittest
import uuid
from unittest.mock import patch

from backend.mobster.http_api import FeedHttpApi
from backend.mobster.media_delivery import NeonMediaDeliveryAdapter
from backend.mobster.migrations import apply_migrations
from backend.mobster.private_media_gateway import PREFIX, CHUNK_BYTES

DSN=os.getenv("MOBSTER_EPHEMERAL_TEST_DATABASE_URL")

def new():
    return str(uuid.uuid4())

class SyntheticOrigin:
    bucket="private-fixture"
    def __init__(self,data,key,version):
        self.data,self.key,self.version=data,key,version
        self.client=self
        self.opens=0
        self.last_body=None
    def create_media_url(self,*args,**kwargs):
        raise AssertionError("private media must not issue provider URLs")
    def get_object_version(self,key,digest):
        assert key==self.key and digest==hashlib.sha256(self.data).hexdigest()
        return self.version
    def get_object(self,**kwargs):
        assert kwargs["Bucket"]==self.bucket and kwargs["Key"]==self.key
        assert kwargs["IfMatch"]=='"fixtureetag"'
        self.opens+=1
        first,last=(0,len(self.data)-1)
        if "Range" in kwargs:
            first,last=map(int,kwargs["Range"].removeprefix("bytes=").split("-"))
        raw=self.data[first:last+1]
        self.last_body=io.BytesIO(raw)
        result={"Body":self.last_body,"ContentLength":len(raw)}
        if "Range" in kwargs:
            result["ContentRange"]=f"bytes {first}-{last}/{len(self.data)}"
        return result

@unittest.skipUnless(DSN,"requires isolated disposable PostgreSQL")
class PrivateGatewayPostgres(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import conninfo_to_dict
        conninfo=conninfo_to_dict(DSN)
        host=conninfo.get("host", "")
        assert (conninfo.get("dbname", "").startswith("ephemeral_") and host.startswith("/")
                and "," not in host and os.path.isdir(host)
                and not conninfo.get("hostaddr") and not conninfo.get("service")
                and DSN not in (os.environ.get("DATABASE_URL"),os.environ.get("MOBSTER_DATABASE_URL")))
        cls.schema="private_gateway_"+uuid.uuid4().hex
        cls.role="private_runtime_"+uuid.uuid4().hex
        with psycopg.connect(DSN) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema)))
            db.execute(sql.SQL("CREATE ROLE {} LOGIN NOBYPASSRLS NOSUPERUSER NOCREATEROLE").format(sql.Identifier(cls.role)))
        cls.addClassCleanup(cls.clean)
        with cls.admin() as db:
            apply_migrations(db)
            role,schema=sql.Identifier(cls.role),sql.Identifier(cls.schema)
            db.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema,role))
            db.execute(sql.SQL("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(schema,role))
            db.execute(sql.SQL("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA {} TO {}").format(schema,role))
            db.execute(sql.SQL("REVOKE INSERT,UPDATE,DELETE ON mobster_feature_activation,fluxhub_schema_migration FROM {}").format(role))

    @classmethod
    def admin(cls):
        import psycopg
        return psycopg.connect(DSN,options="-c search_path="+cls.schema+",public")

    @classmethod
    def runtime(cls):
        import psycopg
        db=psycopg.connect(DSN,user=cls.role,options="-c search_path="+cls.schema+",public")
        assert db.execute("SELECT row_security_active('content_item')").fetchone()[0]
        return db

    @classmethod
    def clean(cls):
        import psycopg
        from psycopg import sql
        with psycopg.connect(DSN) as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema)))
            db.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(cls.role)))

    def setUp(self):
        self.author,self.viewer,self.other,self.asset=map(lambda _:new(),range(4))
        self.tokens={a:new() for a in (self.author,self.viewer,self.other)}
        self.data=b"x"*(CHUNK_BYTES*2)
        digest=hashlib.sha256(self.data).hexdigest()
        key="private/fluxhub/immutable/"+self.asset+"/"+digest
        version="sha256:"+digest+":fixtureetag:stamp"
        with self.admin() as db:
            for owner in self.tokens:
                db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES(%s,%s)",(owner,"fixture_"+owner.replace("-","")[:10]))
                db.execute("""INSERT INTO fluxhub_auth_session
                    (session_id,account_id,access_token_sha256,access_expires_at,step_up_at)
                    VALUES(%s,%s,%s,now()+interval '1 hour',now())""",
                    (new(),owner,hashlib.sha256(self.tokens[owner].encode("ascii")).digest()))
            db.execute("INSERT INTO account_follow(follower_account_id,followed_account_id) VALUES(%s,%s)",(self.viewer,self.author))
            db.execute("""INSERT INTO mobster_account_privacy(account_id,account_mode) VALUES(%s,'private')""",(self.author,))
            db.execute("""INSERT INTO content_item(content_id,creator_account_id,media_type,mime_type,title,
                visibility,publication_state,rights_state,moderation_state,safety_state,availability_state,published_at)
                VALUES(%s,%s,'video','video/mp4','synthetic fixture','public','published','cleared','approved','clean','available',now())""",
                (self.asset,self.author))
            db.execute("""INSERT INTO fluxhub_upload_session(upload_id,creator_account_id,idempotency_key,request_digest,
                display_name,declared_mime_type,expected_size_bytes,visibility,storage_provider,storage_upload_id,
                storage_object_key,state,verified_sha256,detected_mime_type,actual_size_bytes,object_version,content_id,
                expires_at,finalized_at)
                VALUES(%s,%s,%s,%s,'fixture.mp4','video/mp4',%s,'public','fixture',%s,%s,'verified',%s,'video/mp4',%s,%s,%s,
                    now()+interval '1 day',now())""",
                (new(),self.author,new(),digest,len(self.data),new(),key,digest,len(self.data),version,self.asset))
        self.origin=SyntheticOrigin(self.data,key,version)
        self.api=FeedHttpApi(self.runtime,b"x"*32,
            lambda t:next((a for a,v in self.tokens.items() if v==t),None),
            media_delivery=NeonMediaDeliveryAdapter(self.origin))
        self.flags=self.enterContext(patch.dict(os.environ,{
            "MOBSTER_ACCOUNT_PRIVACY_ENABLED":"true","MOBSTER_FOLLOW_APPROVAL_ENABLED":"true",
            "MOBSTER_PRIVATE_DELIVERY_VERIFIED_ENABLED":"true","MOBSTER_PRIVATE_ORIGINAL_GATEWAY_ENABLED":"true",
            "MOBSTER_PRIVATE_MEDIA_ORIGIN":"https://fixture.example",
            "MOBSTER_PRIVATE_PROVIDER_READ_MONTHLY_BYTES":"100000000",
            "MOBSTER_PRIVATE_EGRESS_MONTHLY_BYTES":"100000000",
            "MOBSTER_PRIVATE_ORIGIN_OPERATIONS_MONTHLY_BYTES":"1000"}))
        self.path=PREFIX+"catalogue_asset/"+self.asset+"/"+self.asset+"/video"

    def call(self,actor=None,method="GET",path=None,body=None,**headers):
        got=[]
        data=json.dumps(body).encode() if body is not None else b""
        env={"PATH_INFO":path or self.path,"REQUEST_METHOD":method,
            "CONTENT_LENGTH":str(len(data)),"CONTENT_TYPE":"application/json","wsgi.input":io.BytesIO(data),**headers}
        if actor is not None:
            env["HTTP_AUTHORIZATION"]="Bearer "+self.tokens[actor]
        result=self.api(env,lambda status,h:got.append((status,dict(h))))
        status,h=got[0]
        return int(status[:3]),h,result

    def test_private_gateway_real_rls_and_revocation(self):
        for actor,expected in [(None,401),(self.other,404)]:
            status,_,stream=self.call(actor)
            self.assertEqual((status,b"".join(stream)),(expected,b""))
        self.assertEqual(self.origin.opens,0)
        status,headers,stream=self.call(self.viewer,HTTP_RANGE="bytes=4-8")
        self.assertEqual((status,b"".join(stream)),(206,self.data[4:9]))
        self.assertEqual(headers["Content-Range"],f"bytes 4-8/{len(self.data)}")
        status,_,stream=self.call(self.viewer)
        self.assertEqual(status,200)
        self.assertEqual(next(stream),self.data[:CHUNK_BYTES])
        # A previously granted request is stopped, not merely future URLs.
        with self.admin() as db:
            db.execute("DELETE FROM account_follow WHERE follower_account_id=%s AND followed_account_id=%s",(self.viewer,self.author))
        self.assertEqual(list(stream),[])
        self.assertTrue(self.origin.last_body.closed)
        status,_,stream=self.call(self.viewer)
        self.assertEqual((status,b"".join(stream)),(404,b""))

    def test_budget_and_session_recheck_real_database(self):
        with patch.dict(os.environ,{"MOBSTER_PRIVATE_PROVIDER_READ_MONTHLY_BYTES":"1"}):
            status,_,stream=self.call(self.viewer)
            self.assertEqual((status,b"".join(stream)),(429,b""))
        self.assertEqual(self.origin.opens,0)
        status,_,stream=self.call(self.viewer)
        self.assertEqual(status,200)
        self.assertEqual(len(next(stream)),CHUNK_BYTES)
        with self.admin() as db:
            db.execute("UPDATE fluxhub_auth_session SET revoked_at=now() WHERE account_id=%s",(self.viewer,))
        from backend.mobster.ephemeral_api import Problem
        # A revoked token causes a fail-closed midstream stop; no next bytes.
        with self.assertRaises((Problem,StopIteration)):
            next(stream)
        self.assertTrue(self.origin.last_body.closed)

    def test_runtime_role_preflight_detects_migration_write_privilege(self):
        from backend.mobster.runtime_preflight import inspect_runtime
        from psycopg import sql
        with self.admin() as db, db.cursor() as c:
            self.assertFalse(inspect_runtime(c)["ready"])
        with self.runtime() as db, db.cursor() as c:
            self.assertTrue(inspect_runtime(c)["ready"],inspect_runtime(c))
        with self.admin() as db:
            db.execute(sql.SQL("GRANT UPDATE(checksum) ON fluxhub_schema_migration TO {}").format(sql.Identifier(self.role)))
        try:
            with self.runtime() as db, db.cursor() as c:
                receipt=inspect_runtime(c)
                self.assertFalse(receipt["ready"])
                self.assertFalse(receipt["checks"]["migrationLedgerReadOnly"])
        finally:
            with self.admin() as db:
                db.execute(sql.SQL("REVOKE UPDATE(checksum) ON fluxhub_schema_migration FROM {}").format(sql.Identifier(self.role)))

    def test_two_stage_public_to_private_transition(self):
        with self.admin() as db:
            db.execute("DELETE FROM mobster_account_privacy WHERE account_id=%s",(self.author,))
        body={"accountMode":"private","allowMessageRequests":True,"expectedRevision":0}
        from backend.mobster.signup_privacy import private_signup_available
        with self.runtime() as db, db.cursor() as c:
            self.assertFalse(private_signup_available(c))
        status,_,stream=self.call(self.author,"PATCH","/me/privacy",body)
        self.assertEqual(status,503)
        self.assertIn("private_enrollment_disabled",b"".join(stream).decode())
        with self.admin() as db:
            db.execute("UPDATE mobster_feature_activation SET enabled=true,change_ref='isolated fixture' WHERE feature='private_enrollment'")
        with self.runtime() as db, db.cursor() as c:
            self.assertTrue(private_signup_available(c))
        status,_,stream=self.call(self.author,"PATCH","/me/privacy",body)
        result=json.loads(b"".join(stream))
        self.assertEqual(status,200)
        self.assertEqual(result["accountMode"],"public")
        self.assertTrue(result["privatePendingUntil"])
        status,_,stream=self.call(self.author,"PATCH","/me/privacy",body)
        self.assertEqual(json.loads(b"".join(stream))["accountMode"],"public")
        # Advance only the synthetic database's test deadline; never production.
        with self.admin() as db:
            db.execute("UPDATE mobster_private_media_transition SET drain_until=now()-interval '1 second' WHERE account_id=%s",(self.author,))
        status,_,stream=self.call(self.author,"PATCH","/me/privacy",body)
        result=json.loads(b"".join(stream))
        self.assertEqual((status,result["accountMode"]),(200,"private"))
        self.assertNotIn("privatePendingUntil",result)
        with self.admin() as db:
            db.execute("UPDATE mobster_feature_activation SET enabled=false,change_ref='isolated rollback' WHERE feature='private_enrollment'")
        status,_,stream=self.call(self.author,"GET","/me/privacy")
        result=json.loads(b"".join(stream))
        self.assertEqual((status,result["accountMode"],result["privateEnrollment"]),(200,"private",False))
        status,_,stream=self.call(self.other)
        self.assertEqual((status,b"".join(stream)),(404,b""))
