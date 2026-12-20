import os
import unittest
from unittest.mock import MagicMock, patch

from mobster import comment_gifs as gifs
from mobster import comment_service


KLIPY = {
    "slug": "thumbs-up", "title": "Thumbs up",
    "file": {"sm": {"gif": {"url": "https://static.klipy.com/a.gif"}},
             "xs": {"jpg": {"url": "https://static1.klipy.com/a.jpg"}}},
    "username": "creator",
}
GIFS_SO = {"id": "abcdef", "title": "Applause",
           "gifUrl": "https://media.gifs.so/assets/a.gif",
           "thumbnailUrl": "https://media.gifs.so/assets/a.webp"}


class TestCommentGifs(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=True)
    def test_provider_not_configured_by_default(self):
        self.assertEqual(gifs.search_active(), {"items": [], "nextPage": None, "enabled": False})
        with self.assertRaises(gifs.GifProviderUnavailable):
            gifs.search("klipy")

    @patch.dict(os.environ, {"MOBSTER_KLIPY_GIF_KEY": "test",
                             "MOBSTER_GIFS_SO_KEY": "test"}, clear=True)
    def test_providers_do_not_mix_and_separate_requests(self):
        with patch.object(gifs, "_read", return_value={"result": True, "data": {
                "data": [KLIPY, KLIPY, GIFS_SO], "has_next": True}}) as request:
            page = gifs.search("klipy", "अच्छा", 1)
            self.assertEqual([g["id"] for g in page["items"]], ["thumbs-up"])
            self.assertEqual(page["items"][0]["attribution"], "creator")
            self.assertEqual(page["nextPage"], 2)
            self.assertIn("/gifs/search?page=2&per_page=16&q=", request.call_args.args[0])
        with patch.object(gifs, "_read", return_value={"items": [GIFS_SO, KLIPY]}) as request:
            page = gifs.search("gifs_so", "clap")
            self.assertEqual([g["id"] for g in page["items"]], ["abcdef"])
            self.assertEqual(request.call_args.args[1], {"x-api-key": "test"})

    @patch.dict(os.environ, {"MOBSTER_KLIPY_GIF_KEY": "test",
                             "MOBSTER_GIFS_SO_KEY": "test"}, clear=True)
    def test_does_not_deliver_sponsored_response(self):
        with patch.object(gifs, "_read", return_value={"items": [GIFS_SO], "sponsors": [{}]}):
            with self.assertRaises(gifs.GifProviderUnavailable):
                gifs.search("gifs_so")
        with patch.object(gifs, "_read", return_value={"result": True, "data": {
                "data": [KLIPY, {"type": "ad"}]}}):
            with self.assertRaises(gifs.GifProviderUnavailable):
                gifs.search("klipy")

    @patch.dict(os.environ, {"MOBSTER_KLIPY_GIF_KEY": "test",
                             "MOBSTER_GIFS_SO_KEY": "test"}, clear=True)
    def test_one_active_source_does_not_mix_or_fall_over(self):
        with patch.object(gifs, "search", return_value={"items": [], "nextPage": None}) as search:
            self.assertEqual(gifs.search_active("hello")["source"], "klipy")
            search.assert_called_once_with("klipy", "hello", 0)
            os.environ["MOBSTER_COMMENT_GIF_PROVIDER"] = "gifs_so"
            self.assertEqual(gifs.search_active("hello")["source"], "gifs_so")
            search.assert_called_with("gifs_so", "hello", 0)
            os.environ["MOBSTER_COMMENT_GIF_PROVIDER"] = "invalid"
            self.assertFalse(gifs.search_active("hello")["enabled"])
            self.assertEqual(search.call_count, 2)

    def test_recents_are_scoped_deduplicated_and_bounded(self):
        c = MagicMock()
        cur = c.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value = [("one",), ("one",), ("two",)] + [(str(i),) for i in range(20)]
        owner = "00000000-0000-4000-8000-000000000001"
        result = comment_service.recent_comment_gifs(c, owner, "klipy")
        self.assertEqual(len(result["items"]), 12)
        self.assertEqual(result["items"][:2], [{"provider": "klipy", "id": "one"},
                                              {"provider": "klipy", "id": "two"}])
        stmt, args = cur.execute.call_args.args
        self.assertEqual(args, (owner, "klipy"))
        self.assertIn("author_id=%s AND external_gif_provider=%s", stmt)
        self.assertIn("state IN ('approved','pending')", stmt)

    def test_only_provider_media_hosts_allowed(self):
        for bad in ("https://evil.example/a.gif", "https://media.gifs.so.evil.example/a.gif",
                    "http://media.gifs.so/a.gif", "https://media.gifs.so@evil.example/a.gif",
                    "https://media.gifs.so/a.html", "https://media.gifs.so:444/a.gif"):
            self.assertIsNone(gifs._entry("gifs_so", {**GIFS_SO, "gifUrl": bad}), bad)

    def test_rejects_arbitrary_references_and_out_of_range_search(self):
        with patch.object(gifs, "_read") as read:
            for bad in ("../../secrets", "https://evil.example/a.gif", "a,b", "a" * 181):
                with self.assertRaises(ValueError):
                    gifs.lookup("klipy", bad)
            for query, page in (("x" * 101, 0), ("a", -1), ("a", 31), ("a", True)):
                with self.assertRaises(ValueError):
                    gifs.search("klipy", query, page)
            read.assert_not_called()

    @patch.dict(os.environ, {"MOBSTER_KLIPY_GIF_KEY": "test",
                             "MOBSTER_GIFS_SO_KEY": "test"}, clear=True)
    def test_resolves_canonical_id_and_handles_removed_items(self):
        with patch.object(gifs, "_read", return_value={"result": True, "data": {"data": [KLIPY]}}):
            self.assertEqual(gifs.lookup("klipy", "thumbs-up")["url"], KLIPY["file"]["sm"]["gif"]["url"])
            self.assertIsNone(gifs.lookup("klipy", "not-returned"))
        with patch.object(gifs, "_read", return_value=GIFS_SO):
            self.assertEqual(gifs.lookup("gifs_so", "abcdef")["id"], "abcdef")

    def test_gif_and_existing_attachment_are_mutually_exclusive(self):
        identifier = "00000000-0000-4000-8000-000000000001"
        with self.assertRaisesRegex(ValueError, "invalid GIF"):
            comment_service.change_comment(None, identifier, {
                "action": "create", "postId": identifier, "commentId": identifier, "body": "",
                "attachmentId": identifier, "gif": {"provider": "klipy", "id": "thumbs-up"}})


if __name__ == "__main__":
    unittest.main()
