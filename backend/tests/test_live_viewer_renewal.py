import unittest
from backend.tests.live_env import isolated_live_environment
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
from backend.mobster.native_live_grants import LiveGrantService,digest
from backend.mobster.native_live_control import LiveNotFound

ROOM="11111111-1111-4111-8111-111111111111"
OWNER="22222222-2222-4222-8222-222222222222"
TOKEN="a"*43
NOW=datetime(2026,12,11,tzinfo=timezone.utc)
class Conn:
    def __init__(self,rows):
        self.rows=iter(rows)
        self.calls=[]
    def cursor(self): return self
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def execute(self,sql,params): self.calls.append((sql,params))
    def fetchone(self): return next(self.rows)
@isolated_live_environment
class ViewerRenewalTests(unittest.TestCase):
    def setUp(self):
        self.flags=patch.dict("os.environ",{"MOBSTER_NATIVE_LIVE_CONTROL_ENABLED":"true",
            "MOBSTER_NATIVE_LIVE_GRANTS_ENABLED":"true","MOBSTER_NATIVE_LIVE_PLAYBACK_ENABLED":"true",
            "MOBSTER_NATIVE_LIVE_HLS_ROOM_ID":ROOM})
        self.flags.start()
        self.addCleanup(self.flags.stop)
    def test_renew_exact_digest_without_rotation(self):
        expiry=NOW+timedelta(seconds=120)
        conn=Conn([(ROOM,),(expiry,)])
        result=LiveGrantService(conn).renew_view(OWNER,ROOM,TOKEN)
        self.assertEqual(result["expiresAt"],expiry.isoformat())
        self.assertNotIn("grant",result)
        self.assertIn("FOR UPDATE OF r",conn.calls[0][0])
        self.assertIn("account_block",conn.calls[0][0])
        sql,args=conn.calls[1]
        self.assertEqual(args,(ROOM,OWNER,digest(TOKEN)))
        for term in ("g.purpose='view'","g.revoked_at IS NULL","g.expires_at>now()",
                     "g.token_sha256=%s","interval '30 minutes'","interval '120 seconds'"):
            self.assertIn(term,sql)
        self.assertNotIn("SET token_sha256",sql)
        for sql,args in conn.calls:
            self.assertEqual(sql.count("%s"),len(args))
    def test_revoked_replaced_or_expired_cannot_renew(self):
        with self.assertRaises(PermissionError):
            LiveGrantService(Conn([(ROOM,),None])).renew_view(OWNER,ROOM,TOKEN)
    def test_ineligible_and_disabled_fail_closed(self):
        conn=Conn([None])
        with self.assertRaises(LiveNotFound):
            LiveGrantService(conn).renew_view(OWNER,ROOM,TOKEN)
        self.assertEqual(len(conn.calls),1)
        with patch.dict("os.environ",{"MOBSTER_NATIVE_LIVE_PLAYBACK_ENABLED":"false"}):
            conn=Conn([])
            with self.assertRaises(LiveNotFound):
                LiveGrantService(conn).renew_view(OWNER,ROOM,TOKEN)
            self.assertFalse(conn.calls)
