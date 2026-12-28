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

    def test_entry_lookup_requires_exact_account_kind_and_hash(self):
        now = datetime.now(timezone.utc)
        self.cursor.fetchone.return_value = (URL, "Video", "", "creator", "Video", now)
        key = library._hash(URL).hex()
        result = library.get_entry(self.connection, ACCOUNT, "history", key)
        self.assertEqual(result["item"]["url"], URL)
        sql, params = self.cursor.execute.call_args.args
        self.assertIn("account_id = %s AND kind = %s AND url_hash = %s", sql)
        self.assertEqual(params, (ACCOUNT, "history", library._hash(URL)))
        self.cursor.fetchone.return_value = None
        self.assertEqual(library.get_entry(self.connection, ACCOUNT, "liked", key), {"item": None})
        self.assertEqual(self.cursor.execute.call_args.args[1][1], "liked")

    def test_bad_entry_key_never_queries_database(self):
        for key in (None, "", "f"*63, "G"*64, "a"*65):
            with self.assertRaises(ValueError):
                library.get_entry(self.connection, ACCOUNT, "history", key)
        self.connection.cursor.assert_not_called()

    def test_explicit_mutation_once_replays_without_second_write(self):
        from unittest.mock import patch
        key = "12345678-1234-4234-9234-123456789abc"
        payload = {"action":"put","url":URL,"title":"Video"}
        self.cursor.fetchone.side_effect = [None, (0,)]
        with patch.object(library,"change_entry",return_value={"selected":True}) as change:
            result, replayed = library.change_entry_once(self.connection,ACCOUNT,"saved",payload,key)
            self.assertEqual(result,{"selected":True});self.assertFalse(replayed)
            change.assert_called_once_with(self.connection,ACCOUNT,"saved",payload)
            sql,params=self.cursor.execute.call_args.args
            self.assertIn("INSERT INTO mobster_library_mutation_receipt",sql)
            self.assertEqual(params[:2],(ACCOUNT,key)); digest=params[2]
            self.cursor.fetchone.side_effect = None
            self.cursor.fetchone.return_value = (digest,{"selected":True})
            result,replayed=library.change_entry_once(self.connection,ACCOUNT,"saved",payload,key)
            self.assertTrue(replayed);self.assertEqual(result,{"selected":True})
            self.assertEqual(change.call_count,1)
            sql,params=self.cursor.execute.call_args.args
            self.assertIn("account_id=%s AND mutation_id=%s",sql);self.assertEqual(params,(ACCOUNT,key))
            with self.assertRaises(library.LibraryMutationConflict):
                library.change_entry_once(self.connection,ACCOUNT,"saved",dict(payload,title="Different"),key)
            self.assertEqual(change.call_count,1)

    def test_receipt_validation_and_capacity_do_not_apply_mutation(self):
        from unittest.mock import patch
        with patch.object(library,"change_entry") as change:
            with self.assertRaises(ValueError):library.change_entry_once(self.connection,ACCOUNT,"saved",{"action":"toggle"},"bad")
            self.cursor.fetchone.side_effect=[None,(library.MUTATION_RECEIPT_LIMIT,)]
            with self.assertRaises(library.LibraryMutationReceiptLimit):
                library.change_entry_once(self.connection,ACCOUNT,"saved",{"action":"remove","url":URL},"12345678-1234-4234-9234-123456789abc")
            change.assert_not_called()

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


    def test_explicit_public_like_canonicalizes_and_marks_without_backfill(self):
        self.cursor.fetchone.return_value = (0, False)
        alias = "https://youtube.com/shorts/abcdefghijk"
        library.change_entry(self.connection, ACCOUNT, "liked",
            {"action":"put", "url":alias, "title":"Video", "publicReaction":True})
        calls = self.cursor.execute.call_args_list
        marked = next(call for call in calls if "public_reaction_key=EXCLUDED.public_reaction_key" in call.args[0])
        self.assertEqual(marked.args[1][-1], "youtube:abcdefghijk")
        self.assertTrue(any("AND (kind<>%s OR url_hash<>%s)" in call.args[0] for call in calls))
        self.assertFalse(any(call.args[0].strip().startswith("UPDATE mobster_library_entry") for call in calls))

    def test_public_remove_uses_canonical_identity_and_owner(self):
        library.change_entry(self.connection, ACCOUNT, "liked",
            {"action":"remove","url":"https://youtu.be/abcdefghijk","publicReaction":True})
        sql, params = self.cursor.execute.call_args.args
        self.assertIn("account_id=%s AND kind=%s",sql)
        self.assertIn("url_hash=%s OR public_reaction_key=%s",sql)
        self.assertEqual(params[-1],"youtube:abcdefghijk")

    def test_public_reaction_state_only_reads_marked_votes_and_private_saved(self):
        self.cursor.fetchall.return_value = [("liked",), ("saved",)]
        result = library.reaction_state(self.connection, ACCOUNT, "https://youtu.be/abcdefghijk", public_reaction=True)
        self.assertEqual(result, {"saved":True,"liked":True,"disliked":False})
        sql,args=self.cursor.execute.call_args.args
        self.assertIn("kind IN ('liked','disliked') AND public_reaction_key=%s",sql)
        self.assertEqual(args[2],"youtube:abcdefghijk")

    def test_old_private_reaction_never_sets_public_marker(self):
        self.cursor.fetchone.return_value = (0, False)
        library.change_entry(self.connection, ACCOUNT, "liked",
            {"action":"put","url":"https://youtu.be/abcdefghijk","title":"Video"})
        self.assertFalse(any("public_reaction_key" in c.args[0] for c in self.cursor.execute.call_args_list))

    def test_invalid_public_flag_rejected(self):
        for kind, payload in (("saved", {"action":"put","url":URL,"title":"T","publicReaction":True}),
                              ("liked", {"action":"put","url":URL,"title":"T","publicReaction":False})):
            with self.assertRaises(ValueError):
                library.change_entry(self.connection,ACCOUNT,kind,payload)
        self.connection.cursor.assert_not_called()

    def test_public_aggregate_excludes_private_blocked_disabled_and_dislikes(self):
        import sqlite3
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE fluxhub_account(account_id TEXT,account_status TEXT);
            CREATE TABLE account_block(blocker_account_id TEXT,blocked_account_id TEXT);
            CREATE TABLE mobster_library_entry(account_id TEXT,kind TEXT,public_reaction_key TEXT);
            INSERT INTO fluxhub_account VALUES ('viewer','active'),('a','active'),('b','active'),('c','disabled');
            INSERT INTO mobster_library_entry VALUES
                ('viewer','liked','youtube:v'),('a','liked','youtube:v'),
                ('b','disliked','youtube:v'),('a','liked',NULL),('c','liked','youtube:v');
        """)
        class Adapter:
            def execute(self, sql, args): self.cursor=db.execute(sql.replace("%s","?"),args)
            def fetchone(self): return self.cursor.fetchone()
        self.assertEqual(library.public_video_like_count(Adapter(),"viewer","youtube:v"),2)
        db.execute("INSERT INTO account_block VALUES ('a','viewer')")
        self.assertEqual(library.public_video_like_count(Adapter(),"viewer","youtube:v"),1)
