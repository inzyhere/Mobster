import unittest
import uuid
from unittest.mock import MagicMock
from backend.mobster.hls_package_storage import object_key, inventory_rows, cleanup_one


class HlsStorageTests(unittest.TestCase):
    def test_exact_inventory(self):
        info={"sizeBytes":10,"sha256":"a"*64}
        inventory={"master":info,"variants":[
            {"quality":144,"playlist":info,"segments":[dict(info,name="seg000.ts")]},
            {"quality":240,"playlist":info,"segments":[dict(info,name="seg000.ts")]}],
            "totalBytes":50}
        rows=inventory_rows(inventory)
        self.assertEqual(len(rows),5)
        self.assertEqual(sum(r[1] for r in rows),50)
        inventory["totalBytes"]=49
        with self.assertRaises(ValueError):
            inventory_rows(inventory)

    def test_key_is_private_and_rejects_traversal(self):
        pid=str(uuid.uuid4())
        self.assertEqual(object_key(pid,"144/seg000.ts"),
                         "private/mobster/hls/"+pid+"/144/seg000.ts")
        for path in ("../source.mp4","144/../master.m3u8","https://example.com/x","144/seg1000.ts"):
            with self.assertRaises(ValueError):
                object_key(pid,path)

    def test_retirement_precedes_delete(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        storage=MagicMock(PROVIDER="neon_object_storage")
        pid,cid,owner=(str(uuid.uuid4()) for _ in range(3))
        row=(pid,cid,owner,"a"*64,"source-version","ready",50,object())
        cur.fetchone.side_effect=[(True,),row,None]
        self.assertEqual(cleanup_one(db,storage),"retired")
        storage.delete_object.assert_not_called()
        row=row[:5]+("failed",)+row[6:]
        cur.fetchone.side_effect=[(True,),row,None,("144/seg000.ts",)]
        self.assertEqual(cleanup_one(db,storage),"object_cleaned")
        storage.delete_object.assert_called_once_with(object_key(pid,"144/seg000.ts"))

    def test_failed_delete_keeps_reservation(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        storage=MagicMock(PROVIDER="neon_object_storage")
        pid,cid,owner=(str(uuid.uuid4()) for _ in range(3))
        row=(pid,cid,owner,"a"*64,"source-version","failed",50,object())
        cur.fetchone.side_effect=[(True,),row,None,("master.m3u8",)]
        storage.delete_object.side_effect=OSError("unavailable")
        with self.assertRaises(OSError):
            cleanup_one(db,storage)
        self.assertFalse(any("reserved_bytes=0" in c.args[0] or
                             "deleted_at=now()" in c.args[0] for c in cur.execute.call_args_list))
