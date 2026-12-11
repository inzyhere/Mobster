import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock
from backend.mobster.migrations import migration_status


class MigrationReadinessTests(unittest.TestCase):
    def test_pending_unchecked_and_unknown_versions(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = ("fluxhub_schema_migration",)
        cursor.fetchall.return_value = [(1,None),(3,"a"*64)]
        with tempfile.TemporaryDirectory() as root:
            Path(root,"001_first.sql").write_text("SELECT 1;")
            Path(root,"002_second.sql").write_text("SELECT 2;")
            result = migration_status(connection,root)
        self.assertEqual(result["pending"],[2])
        self.assertEqual(result["unchecked"],[1])
        self.assertEqual(result["unknown"],[3])
        self.assertFalse(result["ready"])
        connection.commit.assert_not_called()

    def test_normalized_checksum(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = ("fluxhub_schema_migration",)
        cursor.fetchall.return_value = [(1,hashlib.sha256(b"SELECT 1;").hexdigest())]
        with tempfile.TemporaryDirectory() as root:
            Path(root,"001_first.sql").write_text("BEGIN;\nSELECT 1;\nCOMMIT;")
            self.assertTrue(migration_status(connection,root)["ready"])

    def test_checksum_mismatch(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = ("fluxhub_schema_migration",)
        cursor.fetchall.return_value = [(1,"a"*64)]
        with tempfile.TemporaryDirectory() as root:
            Path(root,"001_first.sql").write_text("SELECT 1;")
            self.assertEqual(migration_status(connection,root)["checksumMismatch"],[1])
