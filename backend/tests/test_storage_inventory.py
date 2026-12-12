import unittest
from unittest.mock import MagicMock
from backend.mobster.storage_inventory import capacity_report, reconcile_page
from backend.mobster.storage_location_service import mark_location_verified, StorageLocationError

class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.conn=MagicMock()
        self.cur=self.conn.cursor.return_value.__enter__.return_value
        self.storage=MagicMock()
        self.storage.PROVIDER="neon_object_storage"

    def test_page_classifies_without_deletion(self):
        self.storage.inventory_page.return_value={"items":[
            {"key":"a","sizeBytes":10},{"key":"b","sizeBytes":20},{"key":"c","sizeBytes":30}
        ],"nextCursor":"next"}
        self.cur.fetchall.side_effect=[[("a",10),("b",15)],[("a",10)]]
        result=reconcile_page(self.conn,self.storage)
        self.assertEqual(result["counts"],{"matched":1,"sizeMismatch":1,"unreferenced":1})
        self.assertEqual(result["pageBytes"],60)
        self.assertEqual(result["nextCursor"],"next")
        self.storage.delete_object.assert_not_called()
        self.conn.commit.assert_not_called()

    def test_capacity_does_not_double_count_registered_origins(self):
        self.cur.fetchall.side_effect=[[("p",1,100)],[("p",1,100)]]
        result=capacity_report(self.conn)
        self.assertEqual(result["reservedBytes"],100)
        self.assertEqual(result["providers"][0]["registeredBytes"],100)

    def test_inventory_refuses_duplicate_keys(self):
        self.storage.inventory_page.return_value={"items":[
            {"key":"a","sizeBytes":10},{"key":"a","sizeBytes":10}]}
        with self.assertRaises(ValueError):
            reconcile_page(self.conn,self.storage)
        self.conn.cursor.assert_not_called()

    def test_retired_locations_cannot_be_reactivated(self):
        self.cur.fetchone.return_value=None
        with self.assertRaises(StorageLocationError):
            mark_location_verified(self.conn,"11111111-1111-4111-8111-111111111111",
                observed_sha256="a"*64,observed_size_bytes=10)
        self.assertIn("deletion_status = 'not_requested'",self.cur.execute.call_args.args[0])
