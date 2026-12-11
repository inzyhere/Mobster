import unittest
from unittest.mock import MagicMock
from backend.mobster.storage_lifecycle import cleanup_abandoned, reserve_capacity, staging_keys

OWNER="11111111-1111-4111-8111-111111111111"
UPLOAD="22222222-2222-4222-8222-222222222222"
KEY="private/mobster/"+OWNER+"/"+UPLOAD

class StorageLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.conn=MagicMock()
        self.cur=self.conn.cursor.return_value.__enter__.return_value
        self.storage=MagicMock()
        self.storage.PROVIDER="neon_object_storage"

    def test_account_and_platform_quota(self):
        self.cur.fetchone.return_value=(80,900)
        self.assertTrue(reserve_capacity(self.cur,OWNER,20,owner_limit=100,total_limit=1000))
        self.assertFalse(reserve_capacity(self.cur,OWNER,21,owner_limit=100,total_limit=1000))
        self.assertFalse(reserve_capacity(self.cur,OWNER,101,owner_limit=1000,total_limit=1000))
        self.assertIn("pg_advisory_xact_lock",self.cur.execute.call_args_list[0].args[0])

    def test_known_abandoned_staging_releases_reservation(self):
        self.cur.fetchone.side_effect=[(UPLOAD,OWNER,UPLOAD,KEY),None]
        self.cur.rowcount=1
        self.assertEqual(cleanup_abandoned(self.conn,self.storage),{"cleaned":1,"skipped":0})
        self.storage.abort_upload.assert_called_once_with(storage_upload_id=UPLOAD,object_key=KEY)
        sql=self.cur.execute.call_args_list[0].args[0]
        self.assertIn("content_id IS NULL",sql)
        self.assertIn("interval '24 hours'",sql)
        self.assertIn("FOR UPDATE OF u SKIP LOCKED",sql)

    def test_immutable_and_unknown_keys_are_never_deleted(self):
        self.cur.fetchone.side_effect=[(UPLOAD,OWNER,UPLOAD,"private/fluxhub/immutable/"+UPLOAD),None]
        self.assertEqual(cleanup_abandoned(self.conn,self.storage),{"cleaned":0,"skipped":1})
        self.storage.abort_upload.assert_not_called()

    def test_failed_deletion_retains_reservation(self):
        self.cur.fetchone.return_value=(UPLOAD,OWNER,UPLOAD,KEY)
        self.storage.abort_upload.side_effect=RuntimeError("storage unavailable")
        with self.assertRaises(RuntimeError):
            cleanup_abandoned(self.conn,self.storage)
        self.conn.rollback.assert_called_once()
        self.conn.commit.assert_not_called()

    def test_both_historical_prefixes_are_recognized(self):
        self.assertEqual(staging_keys(OWNER,UPLOAD),{KEY,"private/fluxhub/"+OWNER+"/"+UPLOAD})
