import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock

from backend.mobster import library_service as library

ACCOUNT = "11111111-1111-4111-8111-111111111111"
URL = "https://example.com/video"


class LibraryServiceTests(unittest.TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.cursor = self.connection.cursor.return_value.__enter__.return_value

    def test_rejects_owner_in_payload_and_credentials_in_url(self):
        for payload in [
            {"action": "put", "url": URL, "title": "Video", "accountId": ACCOUNT},
            {"action": "put", "url": "https://name:password@example.com/video", "title": "Video"},
            {"action": "remove", "url": "file:///private/video"},
            {"action": "clear"},
        ]:
            with self.assertRaises(ValueError):
                library.change_entry(self.connection, ACCOUNT, "saved", payload)
        self.connection.cursor.assert_not_called()

    def test_list_keyset_cursor_is_account_scoped(self):
        now = datetime.now(timezone.utc)
        row = (URL, "Video", "", "", "Video", now, b"a" * 32)
        self.cursor.fetchall.return_value = [row, row]
        result = library.list_entries(self.connection, ACCOUNT, "history", limit=1)
        self.assertEqual(len(result["items"]), 1)
        self.assertIsNotNone(result["nextCursor"])
        library.list_entries(self.connection, ACCOUNT, "history", cursor=result["nextCursor"])
        sql, params = self.cursor.execute.call_args.args
        self.assertIn("account_id = %s AND kind = %s", sql)
        self.assertEqual(params[:2], [ACCOUNT, "history"])
        self.assertEqual(params[2:4], [now, b"a" * 32])

    def test_like_removes_opposite_reaction_for_same_owner(self):
        self.cursor.fetchone.return_value = (0, False)
        self.assertEqual(library.change_entry(self.connection, ACCOUNT, "liked",
                         {"action": "put", "url": URL, "title": "Video"}), {"selected": True})
        sql, params = self.cursor.execute.call_args.args
        self.assertIn("DELETE FROM mobster_library_entry WHERE account_id = %s", sql)
        self.assertEqual(params, (ACCOUNT, "disliked", library._hash(URL)))

    def test_full_collection_is_not_silently_pruned(self):
        self.cursor.fetchone.return_value = (library.COLLECTION_LIMIT, False)
        with self.assertRaises(library.LibraryLimitReached):
            library.change_entry(self.connection, ACCOUNT, "saved",
                                 {"action": "put", "url": URL, "title": "Video"})
        self.assertEqual(self.cursor.execute.call_count, 2)

    def test_history_clear_is_owner_scoped(self):
        self.assertEqual(library.change_entry(self.connection, ACCOUNT, "history",
                         {"action": "clear"}), {"cleared": True})
        sql, params = self.cursor.execute.call_args.args
        self.assertIn("WHERE account_id = %s AND kind = 'history'", sql)
        self.assertEqual(params, (ACCOUNT,))

    def test_bad_cursor_does_not_query_database(self):
        with self.assertRaises(ValueError):
            library.list_entries(self.connection, ACCOUNT, "history", cursor="not-a-cursor")
        self.connection.cursor.assert_not_called()

    def test_reaction_state_is_private_and_returns_all_three_flags(self):
        self.cursor.fetchall.return_value = [("liked",), ("saved",)]
        self.assertEqual(library.reaction_state(self.connection, ACCOUNT, URL),
                         {"saved": True, "liked": True, "disliked": False})
        sql, params = self.cursor.execute.call_args.args
        self.assertIn("WHERE account_id = %s AND url_hash = %s", sql)
        self.assertEqual(params, (ACCOUNT, library._hash(URL)))

    def test_reaction_state_rejects_invalid_url_before_database(self):
        with self.assertRaises(ValueError):
            library.reaction_state(self.connection, ACCOUNT, "file:///private")
        self.connection.cursor.assert_not_called()
