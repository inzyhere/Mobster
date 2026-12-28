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

    @patch.dict(os.environ, {"MOBSTER_KLIPY_GIF_KEY": "legacy-test",
                             "MOBSTER_GIFS_SO_KEY": "test"}, clear=True)
    def test_legacy_klipy_secret_cannot_activate_server_access(self):
        self.assertEqual(gifs.active_provider(), "gifs_so")
        with patch.object(gifs, "_read") as read:
            for call in (lambda: gifs.search("klipy", "clap"), lambda: gifs.lookup("klipy", "clap")):
                with self.assertRaises(gifs.GifProviderUnavailable):
                    call()
            read.assert_not_called()

    @patch.dict(os.environ, {"MOBSTER_KLIPY_CLIENT_GIF_ENABLED":"1", "MOBSTER_KLIPY_PRODUCTION_CLIENT_APP_KEY":"prod-test-fixture",
                             "MOBSTER_GIFS_SO_KEY": "test"}, clear=True)
    def test_one_active_source_admits_direct_klipy_without_proxy(self):
        self.assertEqual(gifs.active_provider(), "klipy")
        with patch.object(gifs, "_read") as read:
            data = gifs.search_active("hello")
            self.assertEqual(data, {"items": [], "nextPage": None, "enabled": False,
                                    "directClient": True, "source": "klipy"})
            read.assert_not_called()
        os.environ["MOBSTER_COMMENT_GIF_PROVIDER"] = "gifs_so"
        self.assertEqual(gifs.active_provider(), "gifs_so")
        os.environ["MOBSTER_COMMENT_GIF_PROVIDER"] = "invalid"
        self.assertFalse(gifs.search_active("hello")["enabled"])

    @patch.dict(os.environ, {"MOBSTER_KLIPY_DEV_ACCOUNT_ID": "11111111-1111-4111-8111-111111111111", "MOBSTER_KLIPY_DEV_CLIENT_APP_KEY":"dev-test-fixture"}, clear=True)
    def test_dev_key_capability_is_only_authenticated_owner_and_not_public(self):
        owner = "11111111-1111-4111-8111-111111111111"
        other = "22222222-2222-4222-8222-222222222222"
        self.assertIsNone(gifs.active_provider())
        self.assertIsNone(gifs.active_provider(other))
        self.assertFalse(gifs.direct_klipy_enabled())
        self.assertTrue(gifs.direct_klipy_enabled(owner))
        self.assertEqual(gifs.active_provider(owner), "klipy")
        with patch.object(gifs, "_read") as read:
            self.assertTrue(gifs.search_active("clap", account_id=owner)["directClient"])
            self.assertFalse(gifs.search_active("clap", account_id=other)["enabled"])
            read.assert_not_called()
        os.environ["MOBSTER_KLIPY_DEV_ACCOUNT_ID"] = "invalid"
        self.assertFalse(gifs.direct_klipy_enabled(owner))

    @patch.dict(os.environ, {
        "MOBSTER_KLIPY_DEV_ACCOUNT_ID": "11111111-1111-4111-8111-111111111111",
        "MOBSTER_KLIPY_DEV_CLIENT_APP_KEY": "dev-test-fixture",
        "MOBSTER_KLIPY_GIF_KEY": "legacy-server-fixture",
    }, clear=True)
    def test_scoped_client_key_never_falls_back_from_production(self):
        owner = "11111111-1111-4111-8111-111111111111"
        other = "22222222-2222-4222-8222-222222222222"
        with patch.object(gifs, "_read") as read:
            self.assertEqual(gifs.klipy_client_config(None), {"enabled": False})
            self.assertEqual(gifs.klipy_client_config(other), {"enabled": False})
            self.assertEqual(gifs.klipy_client_config(owner), {
                "enabled": True, "source": "klipy", "directClient": True,
                "clientAppKey": "dev-test-fixture"})
            self.assertFalse(gifs.direct_klipy_enabled())
            self.assertNotIn("clientAppKey", gifs.search_active("clap", account_id=owner))
            os.environ["MOBSTER_KLIPY_CLIENT_GIF_ENABLED"] = "1"
            # Production flag alone cannot grant either client or moderation
            # access, even to the configured owner.
            for account in (None, owner, other):
                self.assertEqual(gifs.klipy_client_config(account), {"enabled": False})
                self.assertFalse(gifs.direct_klipy_enabled(account))
            os.environ["MOBSTER_KLIPY_PRODUCTION_CLIENT_APP_KEY"] = "invalid/client"
            self.assertEqual(gifs.klipy_client_config(owner), {"enabled": False})
            os.environ["MOBSTER_KLIPY_PRODUCTION_CLIENT_APP_KEY"] = "dev-test-fixture"
            self.assertEqual(gifs.klipy_client_config(owner), {"enabled": False})
            self.assertEqual(gifs.klipy_client_config(other), {"enabled": False})
            os.environ["MOBSTER_KLIPY_PRODUCTION_CLIENT_APP_KEY"] = "prod-test-fixture"
            for account in (owner, other):
                self.assertEqual(gifs.klipy_client_config(account)["clientAppKey"], "prod-test-fixture")
            self.assertEqual(gifs.klipy_client_config(None), {"enabled": False})
            self.assertTrue(gifs.direct_klipy_enabled())
            os.environ["MOBSTER_COMMENT_GIF_PROVIDER"] = "gifs_so"
            self.assertEqual(gifs.klipy_client_config(owner), {"enabled": False})
            read.assert_not_called()

    @patch.dict(os.environ, {
        "MOBSTER_KLIPY_DEV_ACCOUNT_ID": "11111111-1111-4111-8111-111111111111",
        "MOBSTER_KLIPY_GIF_KEY": "legacy-server-fixture",
    }, clear=True)
    def test_missing_development_key_fails_closed(self):
        owner = "11111111-1111-4111-8111-111111111111"
        self.assertEqual(gifs.klipy_client_config(owner), {"enabled": False})
        self.assertFalse(gifs.direct_klipy_enabled(owner))
        self.assertIsNone(gifs.active_provider(owner))
        os.environ["MOBSTER_KLIPY_DEV_CLIENT_APP_KEY"] = "bad key"
        self.assertEqual(gifs.klipy_client_config(owner), {"enabled": False})

    @patch.dict(os.environ, {"MOBSTER_GIFS_SO_KEY": "test"}, clear=True)
    def test_gifs_so_adapter_uses_its_own_request_and_no_other_source(self):
        with patch.object(gifs, "_read", return_value={"items": [GIFS_SO, KLIPY]}) as request:
            page = gifs.search("gifs_so", "clap")
            self.assertEqual([g["id"] for g in page["items"]], ["abcdef"])
            self.assertEqual(request.call_args.args[1], {"x-api-key": "test"})

    @patch.dict(os.environ, {"MOBSTER_GIFS_SO_KEY": "test"}, clear=True)
    def test_does_not_deliver_sponsored_response(self):
        with patch.object(gifs, "_read", return_value={"items": [GIFS_SO], "sponsors": [{}]}):
            with self.assertRaises(gifs.GifProviderUnavailable):
                gifs.search("gifs_so")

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

    def test_recent_reference_retains_valid_original_delivery_and_deduplicates(self):
        delivery = {"url": "https://static.klipy.com/a.gif?track=keep", "previewUrl": "https://static1.klipy.com/a.webp",
                    "title": "Clap", "attribution": ""}
        c = MagicMock()
        cur = c.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value = [("one",None), ("one",delivery), ("two",dict(delivery,url="https://example.org/a.gif"))]
        result = comment_service.recent_comment_gifs(c, "00000000-0000-4000-8000-000000000001", "klipy")
        self.assertEqual(result["items"], [{"provider":"klipy","id":"one","delivery":delivery},
                                          {"provider":"klipy","id":"two"}])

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

    @patch.dict(os.environ, {"MOBSTER_GIFS_SO_KEY": "test"}, clear=True)
    def test_resolves_canonical_id_and_handles_removed_items(self):
        with patch.object(gifs, "_read", return_value=GIFS_SO):
            self.assertEqual(gifs.lookup("gifs_so", "abcdef")["id"], "abcdef")
            self.assertIsNone(gifs.lookup("gifs_so", "removed"))

    def test_gif_and_existing_attachment_are_mutually_exclusive(self):
        identifier = "00000000-0000-4000-8000-000000000001"
        with self.assertRaisesRegex(ValueError, "invalid GIF"):
            comment_service.change_comment(None, identifier, {
                "action": "create", "postId": identifier, "commentId": identifier, "body": "",
                "attachmentId": identifier, "gif": {"provider": "klipy", "id": "thumbs-up"}})

    @patch.dict(os.environ, {"MOBSTER_KLIPY_CLIENT_GIF_ENABLED":"1",
                             "MOBSTER_KLIPY_PRODUCTION_CLIENT_APP_KEY":"prod-test-fixture"}, clear=True)
    def test_expression_capability_is_explicit_and_public_after_activation(self):
        account = "11111111-1111-4111-8111-111111111111"
        other = "22222222-2222-4222-8222-222222222222"
        self.assertNotIn("mediaKinds", gifs.klipy_client_config(account))
        os.environ["MOBSTER_KLIPY_EXPRESSION_MEDIA_ENABLED"] = "1"
        for viewer in (account, other):
            self.assertEqual(gifs.klipy_client_config(viewer)["mediaKinds"], list(gifs.EXPRESSION_KINDS))
        self.assertEqual(gifs.klipy_client_config(None), {"enabled": False})

    def test_expression_delivery_preserves_exact_provider_urls_and_kind(self):
        base = {"url":"https://static.klipy.com/test.webp?ref=keep",
                "previewUrl":"https://static1.klipy.com/test.png",
                "title":"Test reaction", "attribution":"Test creator"}
        for kind in ("gif", "sticker", "static-meme"):
            delivery = dict(base, kind=kind)
            self.assertEqual(gifs.validate_delivery("klipy", delivery), delivery)
            self.assertEqual(gifs.reference("klipy", "same", delivery)["delivery"], delivery)
        clip=dict(base,kind="clip",clipUrl="https://static2.klipy.com/test.mp4?ref=keep")
        self.assertEqual(gifs.validate_delivery("klipy",clip),clip)
        for bad in (dict(clip,clipUrl="https://evil.test/test.mp4"),
                    dict(clip,clipUrl="https://static.klipy.com/test.gif"),
                    dict(base,kind="unknown"),dict(base,kind="sticker",clipUrl=clip["clipUrl"])):
            with self.assertRaises(ValueError): gifs.validate_delivery("klipy",bad)
        with self.assertRaises(ValueError): gifs.validate_delivery("klipy",dict(base,kind="clip"))

    def test_recent_same_slug_in_different_kinds_not_conflated(self):
        c=MagicMock()
        cur=c.cursor.return_value.__enter__.return_value
        delivery={"url":"https://static.klipy.com/test.webp","previewUrl":"https://static.klipy.com/test.webp",
                  "title":"Test", "attribution":""}
        cur.fetchall.return_value=[("same",dict(delivery,kind="sticker")),("same",delivery),
                                  ("same",dict(delivery,kind="sticker"))]
        result=comment_service.recent_comment_gifs(c,"00000000-0000-4000-8000-000000000001","klipy")
        self.assertEqual([gifs.delivery_kind(item["delivery"]) for item in result["items"]],["sticker","gif"])


if __name__ == "__main__":
    unittest.main()
