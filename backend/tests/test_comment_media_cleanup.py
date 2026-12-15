import unittest
from unittest.mock import MagicMock
import uuid

from backend.mobster.comment_media_cleanup import cleanup_comment_media


class CommentMediaCleanupTests(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.cur = self.db.cursor.return_value.__enter__.return_value
        self.identifier = str(uuid.uuid4())
        self.author = str(uuid.uuid4())
        self.digest = "a"*64
        self.key = "private/mobster/comment-media/"+self.author+"/"+self.identifier+"/"+self.digest
        self.cur.fetchall.return_value = [(self.identifier,)]
        self.cur.rowcount = 1
        self.storage = MagicMock()
        self.storage.PROVIDER = "neon_object_storage"

    def test_exact_detached_key_deleted_and_reservation_released(self):
        self.cur.fetchone.side_effect = [(True,), (self.author,self.digest,self.key)]
        self.assertEqual(cleanup_comment_media(self.db,self.storage), {"cleaned":1,"skipped":0})
        self.storage.delete_object.assert_called_once_with(self.key)
        self.assertIn("NOT EXISTS",self.cur.execute.call_args_list[2].args[0])
        self.assertIn("DELETE FROM mobster_comment_media",self.cur.execute.call_args.args[0])

    def test_active_retry_is_skipped(self):
        self.cur.fetchone.return_value = (False,)
        self.assertEqual(cleanup_comment_media(self.db,self.storage), {"cleaned":0,"skipped":1})
        self.storage.delete_object.assert_not_called()

    def test_referenced_or_newly_touched_row_is_skipped(self):
        self.cur.fetchone.side_effect = [(True,), None]
        self.assertEqual(cleanup_comment_media(self.db,self.storage), {"cleaned":0,"skipped":1})
        self.storage.delete_object.assert_not_called()

    def test_wrong_namespace_is_never_deleted(self):
        self.cur.fetchone.side_effect = [(True,), (self.author,self.digest,"private/fluxhub/immutable/asset")]
        self.assertEqual(cleanup_comment_media(self.db,self.storage), {"cleaned":0,"skipped":1})
        self.storage.delete_object.assert_not_called()

    def test_remote_error_keeps_reservation(self):
        self.cur.fetchone.side_effect = [(True,), (self.author,self.digest,self.key)]
        self.storage.delete_object.side_effect = OSError("unavailable")
        with self.assertRaises(OSError):
            cleanup_comment_media(self.db,self.storage)
        self.db.rollback.assert_called()
        self.assertFalse(any("DELETE FROM" in call.args[0] for call in self.cur.execute.call_args_list))
