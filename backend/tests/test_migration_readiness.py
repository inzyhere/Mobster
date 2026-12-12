import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock
from backend.mobster.migrations import migration_status, apply_migrations, MigrationError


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

    def test_exact_legacy_014_checksum_is_accepted_without_reapplying(self):
        source = Path(__file__).resolve().parents[1] / "migrations" / "014_upload_scan_ready_index.sql"
        raw = source.read_bytes()
        legacy = hashlib.sha256(raw).hexdigest()
        self.assertEqual(legacy, "75f166c28f7d968dabcd25e1099888e69d4c3dbbe3a3cbb50a15d17ea112060e")
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = ("fluxhub_schema_migration",)
        cursor.fetchall.return_value = [(14, legacy)]
        with tempfile.TemporaryDirectory() as root:
            path = Path(root, source.name)
            path.write_bytes(raw)
            self.assertTrue(migration_status(connection, root)["ready"])
            self.assertEqual(apply_migrations(connection, root), [])
            self.assertFalse(any("CREATE INDEX" in str(call.args[0])
                                 for call in cursor.execute.call_args_list))
            path.write_bytes(raw + b"\n-- changed\n")
            cursor.fetchone.return_value = ("fluxhub_schema_migration",)
            self.assertEqual(migration_status(connection, root)["checksumMismatch"], [14])
            with self.assertRaises(MigrationError):
                apply_migrations(connection, root)

    def test_other_migrations_do_not_accept_raw_checksum(self):
        raw = b"BEGIN;\nSELECT 1;\nCOMMIT;\n"
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = ("fluxhub_schema_migration",)
        cursor.fetchall.return_value = [(13, hashlib.sha256(raw).hexdigest())]
        with tempfile.TemporaryDirectory() as root:
            Path(root, "013_other.sql").write_bytes(raw)
            self.assertEqual(migration_status(connection, root)["checksumMismatch"], [13])

    def test_later_mismatch_blocks_earlier_unchecked_ledger_write(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value = [(1, None), (2, "a" * 64)]
        with tempfile.TemporaryDirectory() as root:
            Path(root, "001_first.sql").write_text("SELECT 1;")
            Path(root, "002_second.sql").write_text("SELECT 2;")
            with self.assertRaises(MigrationError):
                apply_migrations(connection, root)
        self.assertFalse(any("UPDATE fluxhub_schema_migration SET checksum" in str(call.args[0])
                             for call in cursor.execute.call_args_list))
        connection.rollback.assert_called()

    def test_out_of_order_gap_and_unknown_version_are_rejected(self):
        for ledger in ([(2, None)], [(3, None)]):
            with self.subTest(ledger=ledger), tempfile.TemporaryDirectory() as root:
                connection = MagicMock()
                cursor = connection.cursor.return_value.__enter__.return_value
                cursor.fetchall.return_value = ledger
                Path(root, "001_first.sql").write_text("SELECT 1;")
                Path(root, "002_second.sql").write_text("SELECT 2;")
                with self.assertRaises(MigrationError):
                    apply_migrations(connection, root)
                self.assertFalse(any(call.args[0] == "SELECT 1;" for call in cursor.execute.call_args_list))
