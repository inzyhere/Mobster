import unittest
from unittest.mock import patch
from backend.mobster.live_rehearsal_preflight import configuration, schema_check, FLAGS, SECRET_NAMES
from backend.mobster.native_live_grants import LiveGrantService,digest
from backend.mobster.rate_limit import DatabaseRateLimitMiddleware

ROOM="11111111-1111-4111-8111-111111111111"
OWNER="22222222-2222-4222-8222-222222222222"

class Conn:
    def __init__(self,count=1):
        self.rowcount=count
        self.calls=[]
    def cursor(self): return self
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def execute(self,sql,params=None): self.calls.append((sql,params))

class LiveIntegrationTests(unittest.TestCase):
    def test_exact_revoke_cannot_revoke_newer_credential(self):
        conn=Conn(0)
        result=LiveGrantService(conn).revoke(OWNER,ROOM,"publish",grant="a"*43)
        self.assertEqual(result,{"revoked":True,"matched":False})
        self.assertIn("token_sha256=%s",conn.calls[0][0])
        self.assertEqual(conn.calls[0][1],(ROOM,OWNER,"publish",digest("a"*43)))
        with self.assertRaises(ValueError):
            LiveGrantService(conn).revoke(OWNER,ROOM,"publish",grant="")
    def test_ingest_and_owner_budgets_are_separate(self):
        policy=DatabaseRateLimitMiddleware._policy
        self.assertNotEqual(policy("/live/rooms","POST")[0],
            policy("/live/control/rooms/"+ROOM+"/events","POST")[0])
    def test_publisher_viewer_and_legacy_edge_budgets_are_separate(self):
        policy=DatabaseRateLimitMiddleware._policy
        root="/live/control/rooms/"+ROOM+"/authorize"
        budgets=[policy(root+suffix,"POST") for suffix in ("/publish","/view","")]
        self.assertEqual(len({item[0] for item in budgets}),3)
        self.assertEqual([item[1] for item in budgets],[60,240,240])

    def test_preflight_requires_consistent_flags_and_secrets(self):
        env={name:"true" for name in FLAGS}
        env.update({name:chr(97+i)*43 for i,name in enumerate(SECRET_NAMES)})
        env.update(MOBSTER_LIVE_ROOM_ID=ROOM,MOBSTER_NATIVE_LIVE_HLS_ROOM_ID=ROOM,
            MOBSTER_NATIVE_CAMERA_ROOM_ID=ROOM,MOBSTER_LIVE_CONTROL_ORIGIN="https://example.org")
        self.assertTrue(all(configuration(env).values()))
        env["MOBSTER_NATIVE_CAMERA_ROOM_ID"]=OWNER
        self.assertFalse(configuration(env)["matching_room_ids"])
        env[SECRET_NAMES[0]]=env[SECRET_NAMES[1]]
        self.assertFalse(configuration(env)["distinct_valid_secrets"])
        self.assertFalse(all(configuration({}).values()))
    def test_schema_preflight_is_read_only(self):
        conn=Conn()
        status={"ready":False,"appliedVersion":19,"expectedVersion":39,
            "pending":[20,39],"unknown":[],"unchecked":[15],"checksumMismatch":[]}
        with patch("backend.mobster.live_rehearsal_preflight.migration_status",return_value=status):
            result=schema_check(conn)
        self.assertFalse(result["ready"])
        self.assertEqual(conn.calls[0][0],"SET TRANSACTION READ ONLY")
        self.assertEqual(len(conn.calls),2)
