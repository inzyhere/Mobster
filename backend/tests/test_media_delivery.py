import unittest
from unittest.mock import MagicMock, patch

from backend.mobster.media_delivery import NeonMediaDeliveryAdapter, playback_grant_scope


ASSET = "33333333-3333-4333-8333-333333333333"
POST = "22222222-2222-4222-8222-222222222222"
CREATOR = "11111111-1111-4111-8111-111111111111"
HASH = "a" * 64
VERSION = "sha256:" + HASH + ":etag-1:2026-12-04T00:00:00+00:00"


class FakeCursor:
    def __init__(self, row):
        self.row = row
        self.sql = None
        self.params = None
        self.executions = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params):
        self.executions += 1
        self.sql = sql
        self.params = params

    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, row):
        self.value = FakeCursor(row)

    def cursor(self):
        return self.value


class FakeStorage:
    def __init__(self, current_version=VERSION):
        self.current_version = current_version
        self.version_checks = []
        self.urls = []

    def get_object_version(self, object_key, sha256):
        self.version_checks.append((object_key, sha256))
        return self.current_version

    def create_media_url(self, object_key, mime_type, expires_in):
        self.urls.append((object_key, mime_type, expires_in))
        return "https://storage.example/private-media", min(expires_in, 300)


class MediaDeliveryTests(unittest.TestCase):
    def setUp(self):
        # These existing tests isolate verified PUBLIC-path storage behaviour.
        # Private guard and actual access/range enforcement have dedicated tests.
        for name,value in (("protected_asset",False),("protected_assets",set())):
            patcher=patch("backend.mobster.private_media_gateway."+name,return_value=value)
            patcher.start();self.addCleanup(patcher.stop)
        self.row = (
            "private/fluxhub/immutable/" + ASSET + "/" + HASH,
            VERSION, HASH, "image/jpeg", "image",
        )
        self.storage = FakeStorage()
        self.adapter = NeonMediaDeliveryAdapter(self.storage)
        self.connection = FakeConnection(self.row)
        self.catalogue_item = {
            "contentId": ASSET, "sourceType": "catalogue_asset",
            "mediaType": "image",
        }

    def test_catalogue_asset_get_url_requires_verified_immutable_version(self):
        url = self.adapter.resolve_published_asset(
            self.connection, ASSET, purpose="media", expires_in_seconds=300,
            feed_item=self.catalogue_item, account_id=None,
        )
        self.assertEqual(url, "https://storage.example/private-media")
        self.assertEqual(self.storage.version_checks, [(self.row[0], HASH)])
        self.assertEqual(self.storage.urls[0][1], "image/jpeg")
        self.assertEqual(self.connection.value.params[0], ASSET)

    def test_changed_object_version_fails_closed(self):
        self.storage.current_version = "sha256:" + HASH + ":different-etag:2026-12-04T00:01:00+00:00"
        url = self.adapter.resolve_published_asset(
            self.connection, ASSET, purpose="media", expires_in_seconds=300,
            feed_item=self.catalogue_item, account_id=None,
        )
        self.assertIsNone(url)
        self.assertEqual(self.storage.urls, [])

    def test_malformed_finalized_object_version_is_denied(self):
        malformed = (
            self.row[0], "sha256:" + HASH + "::", HASH, "image/jpeg", "image",
        )
        connection = FakeConnection(malformed)
        url = self.adapter.resolve_published_asset(
            connection, ASSET, purpose="media", expires_in_seconds=300,
            feed_item=self.catalogue_item, account_id=None,
        )
        self.assertIsNone(url)
        self.assertEqual(self.storage.version_checks, [])
        self.assertEqual(self.storage.urls, [])

    def test_thumbnail_is_not_faked_from_original_asset(self):
        url = self.adapter.resolve_published_asset(
            self.connection, ASSET, purpose="thumbnail", expires_in_seconds=300,
            feed_item=self.catalogue_item, account_id=None,
        )
        self.assertIsNone(url)
        self.assertEqual(self.connection.value.params, None)

    def test_inline_video_grants_share_one_verified_source(self):
        row = (*self.row[:3], "video/mp4", "video")
        connection = FakeConnection(row)
        item = dict(self.catalogue_item, mediaType="video")
        with patch("backend.mobster.video_thumbnail.resolve_poster",
                   return_value="https://storage.example/poster") as poster:
            urls = self.adapter.resolve_feed_asset_urls(
                connection, ASSET, purposes=("media", "thumbnail"), expires_in_seconds=300,
                feed_item=item, account_id=CREATOR,
            )
        self.assertEqual(urls, {"media": "https://storage.example/private-media",
                                "thumbnail": "https://storage.example/poster"})
        self.assertEqual(connection.value.executions, 1)
        self.assertEqual(self.storage.version_checks, [(row[0], HASH)])
        poster.assert_called_once_with(connection, self.storage, ASSET, HASH, 300)

    def test_inline_image_skips_impossible_poster(self):
        urls = self.adapter.resolve_feed_asset_urls(
            self.connection, ASSET, purposes=("media", "thumbnail", "media"),
            expires_in_seconds=300, feed_item=self.catalogue_item,
        )
        self.assertEqual(urls, {"media": "https://storage.example/private-media"})
        self.assertEqual(self.connection.value.executions, 1)
        self.assertEqual(len(self.storage.version_checks), 1)

    def test_inline_video_missing_authorization_never_signs(self):
        connection = FakeConnection(None)
        item = dict(self.catalogue_item, mediaType="video")
        self.assertEqual(self.adapter.resolve_feed_asset_urls(
            connection, ASSET, purposes=("media", "thumbnail"), expires_in_seconds=300,
            feed_item=item, account_id=CREATOR), {})
        self.assertEqual(connection.value.executions, 1)
        self.assertEqual(self.storage.version_checks, [])
        self.assertEqual(self.storage.urls, [])

    def test_inline_video_changed_source_never_signs(self):
        connection = FakeConnection((*self.row[:3], "video/mp4", "video"))
        item = dict(self.catalogue_item, mediaType="video")
        self.storage.current_version = "changed"
        with patch("backend.mobster.video_thumbnail.resolve_poster") as poster:
            self.assertEqual(self.adapter.resolve_feed_asset_urls(
                connection, ASSET, purposes=("media", "thumbnail"), expires_in_seconds=300,
                feed_item=item, account_id=CREATOR), {})
        poster.assert_not_called()
        self.assertEqual(self.storage.urls, [])

    def test_inline_poster_failure_preserves_original_grant(self):
        connection = FakeConnection((*self.row[:3], "video/mp4", "video"))
        item = dict(self.catalogue_item, mediaType="video")
        with patch("backend.mobster.video_thumbnail.resolve_poster", side_effect=OSError):
            urls = self.adapter.resolve_feed_asset_urls(
                connection, ASSET, purposes=("media", "thumbnail"), expires_in_seconds=300,
                feed_item=item, account_id=CREATOR)
        self.assertEqual(urls, {"media": "https://storage.example/private-media", "thumbnail": None})
        self.assertEqual(connection.value.executions, 1)

    def test_inline_verification_is_never_reused_between_requests(self):
        for viewer in (None, CREATOR):
            self.adapter.resolve_feed_asset_urls(
                self.connection, ASSET, purposes=("media",), expires_in_seconds=300,
                feed_item=self.catalogue_item, account_id=viewer)
        self.assertEqual(self.connection.value.executions, 2)
        self.assertEqual(len(self.storage.version_checks), 2)
        self.assertEqual(self.connection.value.params[-3:], (CREATOR,CREATOR,CREATOR))

    def test_page_grants_bound_to_occurrence_not_shared_asset(self):
        connection = MagicMock()
        cur = connection.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value = [(0, *self.row), (2, *self.row)]
        requests = [(0, ASSET, self.catalogue_item, ("media",)),
                    (1, ASSET, dict(self.catalogue_item, sourceType="social_post",
                                    contentId=POST), ("media",)),
                    (2, ASSET, self.catalogue_item, ("media",))]
        result = self.adapter.resolve_feed_page_urls(connection, requests,
            expires_in_seconds=300, account_id=CREATOR)
        self.assertEqual(set(result), {0, 2})
        self.assertEqual(len(self.storage.version_checks), 2)
        cur.execute.assert_called_once()
        sql, params = cur.execute.call_args.args
        self.assertIn("CROSS JOIN LATERAL", sql)
        self.assertIn("sp.post_id = r.post", sql)
        self.assertIn("account_follow", sql)
        self.assertEqual(params[4:8], (1, ASSET, POST, "social_post"))
        self.assertEqual(params[-1], CREATOR)

    def test_page_authorization_groups_are_bounded_and_version_failures_deny(self):
        connection = MagicMock()
        cur = connection.cursor.return_value.__enter__.return_value
        cur.fetchall.side_effect = [[(0, *self.row)], [(8, *self.row)]]
        requests = [(i, ASSET, self.catalogue_item, ("media",)) for i in range(9)]
        self.storage.current_version = "changed"
        self.assertEqual(self.adapter.resolve_feed_page_urls(connection, requests,
            expires_in_seconds=300), {})
        self.assertEqual(cur.execute.call_count, 2)
        self.assertEqual(len(cur.execute.call_args_list[0].args[1]), 33)
        self.assertEqual(len(cur.execute.call_args_list[1].args[1]), 5)
        self.assertEqual(self.storage.urls, [])

    def test_page_rejects_ambiguous_positions_and_skips_nonvideo_posters(self):
        connection = MagicMock()
        row = (0, ASSET, self.catalogue_item, ("thumbnail",))
        self.assertEqual(self.adapter.resolve_feed_page_urls(connection, [row],
            expires_in_seconds=300), {})
        with self.assertRaises(ValueError):
            self.adapter.resolve_feed_page_urls(connection, [row, row],
                expires_in_seconds=300)
        connection.cursor.assert_not_called()

    def test_page_video_poster_uses_joined_metadata_without_extra_query(self):
        connection = MagicMock()
        cur = connection.cursor.return_value.__enter__.return_value
        row = (*self.row[:3], "video/mp4", "video")
        poster_hash = "b" * 64
        poster_version = "poster-version"
        cur.fetchall.return_value = [(0, *row, poster_hash, poster_version, False),
                                      (1, *row, None, None, False)]
        item = dict(self.catalogue_item, mediaType="video")
        self.storage.get_object_version = MagicMock(side_effect=[VERSION, poster_version, VERSION])
        result = self.adapter.resolve_feed_page_urls(connection,
            [(i, ASSET, item, ("media", "thumbnail")) for i in range(2)],
            expires_in_seconds=300, account_id=CREATOR)
        self.assertIsNotNone(result[0]["thumbnail"])
        self.assertIsNone(result[1]["thumbnail"])
        self.assertIsNotNone(result[1]["media"])
        cur.execute.assert_called_once()
        sql, params = cur.execute.call_args.args
        self.assertIn("LEFT JOIN LATERAL", sql)
        self.assertIn("source_sha256=verified.verified_sha256", sql)
        self.assertIn("state='ready' AND reserved_bytes>0 AND stale_since IS NULL", sql)
        self.assertEqual(params[-1], [0, 1])
        self.assertEqual(self.storage.get_object_version.call_count, 3)

    def test_changed_batch_poster_preserves_verified_original(self):
        connection = MagicMock()
        cur = connection.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value = [(0, *self.row[:3], "video/mp4", "video",
                                      "b" * 64, "old-poster-version", False)]
        item = dict(self.catalogue_item, mediaType="video")
        self.storage.get_object_version = MagicMock(side_effect=[VERSION, "changed"])
        result = self.adapter.resolve_feed_page_urls(connection,
            [(0, ASSET, item, ("media", "thumbnail"))], expires_in_seconds=300)
        self.assertIsNotNone(result[0]["media"])
        self.assertIsNone(result[0]["thumbnail"])
        self.assertEqual(len(self.storage.urls), 1)
        cur.execute.assert_called_once()

    @patch.dict("os.environ", {"MOBSTER_CUSTOM_THUMBNAIL_ORIGIN": "https://api.example"}, clear=True)
    def test_page_custom_thumbnail_uses_joined_gate_without_per_item_query(self):
        connection = MagicMock()
        cur = connection.cursor.return_value.__enter__.return_value
        row = (*self.row[:3], "video/mp4", "video")
        cur.fetchall.return_value = [(0, *row, None, None, True), (1, *row, None, None, False)]
        item = dict(self.catalogue_item, mediaType="video")
        result = self.adapter.resolve_feed_page_urls(connection,
            [(i, ASSET, item, ("media", "thumbnail")) for i in range(2)], expires_in_seconds=300)
        self.assertEqual(result[0]["thumbnail"], "https://api.example/v1/media/custom-thumbnail/" + ASSET)
        self.assertIsNone(result[1]["thumbnail"])
        self.assertIsNotNone(result[0]["media"])
        self.assertIsNotNone(result[1]["media"])
        cur.execute.assert_called_once()
        self.assertIn("mobster_custom_video_thumbnail", cur.execute.call_args.args[0])
        self.assertIn("publication_state='published'", cur.execute.call_args.args[0])
        connection.transaction.assert_not_called()

    @patch.dict("os.environ", {"MOBSTER_CUSTOM_THUMBNAIL_ORIGIN": "https://api.example"}, clear=True)
    def test_audio_cover_page_uses_public_gate_without_video_fallback(self):
        connection = MagicMock()
        cur = connection.cursor.return_value.__enter__.return_value
        row = (*self.row[:3], "audio/mpeg", "audio")
        cur.fetchall.return_value = [(0, *row, None, None, True), (1, *row, None, None, False)]
        item = dict(self.catalogue_item, mediaType="audio")
        result = self.adapter.resolve_feed_page_urls(connection,
            [(i, ASSET, item, ("thumbnail",)) for i in range(2)], expires_in_seconds=300)
        self.assertEqual(result[0]["thumbnail"], "https://api.example/v1/media/custom-thumbnail/" + ASSET)
        self.assertIsNone(result[1]["thumbnail"])
        self.assertNotIn("media",result[0])
        cur.execute.assert_called_once()
        self.assertIn("verified.media_type IN ('video','audio')",cur.execute.call_args.args[0])
        self.assertIn("verified.media_type='video') poster",cur.execute.call_args.args[0])

    def test_page_media_only_does_not_join_poster_table(self):
        connection = MagicMock()
        cur = connection.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value = [(0, *self.row)]
        self.adapter.resolve_feed_page_urls(connection,
            [(0, ASSET, self.catalogue_item, ("media",))], expires_in_seconds=300)
        self.assertNotIn("mobster_video_thumbnail", cur.execute.call_args.args[0])

    def test_playback_scope_reuses_only_original_video_verification(self):
        row = (*self.row[:3], "video/mp4", "video")
        db = FakeConnection(row)
        item = dict(self.catalogue_item, mediaType="video")
        scope = playback_grant_scope(self.adapter, db, ASSET, item, CREATOR)
        with patch("backend.mobster.media_delivery.time.monotonic", return_value=10), \
                patch("backend.mobster.video_thumbnail.resolve_poster",
                      return_value="https://storage.example/poster"), \
                patch("backend.mobster.video_rendition.resolve_renditions", return_value=[{"quality": 360}]), \
                patch("backend.mobster.hls_delivery.ready_package", return_value={"packageId": POST}):
            def grant(purpose, context=item, viewer=CREATOR):
                return scope.resolve_published_asset(db, ASSET, purpose=purpose,
                    expires_in_seconds=300, feed_item=context, account_id=viewer)
            self.assertIsNone(grant("thumbnail"))
            self.assertIsNotNone(grant("media"))
            self.assertIsNotNone(grant("thumbnail"))
            self.assertEqual(grant("renditions", dict(item, renditionQuality=360)), [{"quality": 360}])
            self.assertEqual(grant("hls"), {"packageId": POST})
            self.assertIsNone(grant("download"))
            self.assertIsNone(grant("thumbnail", dict(item, contentId=POST)))
            self.assertIsNone(grant("thumbnail", viewer=None))
        self.assertEqual(db.value.executions, 1)
        self.assertEqual(len(self.storage.version_checks), 1)

    def test_playback_scope_rechecks_after_window_and_denies_changed_source(self):
        db = FakeConnection((*self.row[:3], "video/mp4", "video"))
        item = dict(self.catalogue_item, mediaType="video")
        scope = playback_grant_scope(self.adapter, db, ASSET, item, CREATOR)
        with patch("backend.mobster.media_delivery.time.monotonic", side_effect=[10, 13, 13]), \
                patch("backend.mobster.video_thumbnail.resolve_poster") as poster:
            def grant(purpose):
                return scope.resolve_published_asset(db, ASSET, purpose=purpose,
                    expires_in_seconds=300, feed_item=item, account_id=CREATOR)
            self.assertIsNotNone(grant("media"))
            self.storage.current_version = "changed"
            self.assertIsNone(grant("thumbnail"))
            self.assertIsNone(grant("thumbnail"))
            poster.assert_not_called()
        self.assertEqual(db.value.executions, 2)

    def test_playback_scope_does_not_escape_request_or_replace_other_adapters(self):
        db = FakeConnection((*self.row[:3], "video/mp4", "video"))
        item = dict(self.catalogue_item, mediaType="video")
        for _ in range(2):
            scope = playback_grant_scope(self.adapter, db, ASSET, item, CREATOR)
            self.assertIsNotNone(scope.resolve_published_asset(db, ASSET, purpose="media",
                expires_in_seconds=300, feed_item=item, account_id=CREATOR))
        self.assertEqual(db.value.executions, 2)
        other = MagicMock()
        self.assertIs(playback_grant_scope(other, db, ASSET, item, CREATOR), other)
        self.assertIs(playback_grant_scope(self.adapter, db, ASSET, item, None), self.adapter)

    def test_inline_download_is_not_allowed(self):
        with self.assertRaises(ValueError):
            self.adapter.resolve_feed_asset_urls(
                self.connection, ASSET, purposes=("download",), expires_in_seconds=300,
                feed_item=self.catalogue_item)
        self.assertEqual(self.connection.value.executions, 0)

    def test_follower_post_context_is_bound_to_exact_attachment_and_viewer(self):
        item = {
            "contentId": POST, "attachmentContentId": ASSET,
            "sourceType": "social_post", "mediaType": "image",
        }
        self.adapter.resolve_published_asset(
            self.connection, ASSET, purpose="media", expires_in_seconds=300,
            feed_item=item, account_id=CREATOR,
        )
        params = self.connection.value.params
        self.assertEqual(params[0], ASSET)
        self.assertEqual(params[4], POST)
        self.assertEqual(params[5], CREATOR)
        self.assertEqual(params[6], CREATOR)
        self.assertEqual(params[7:10], (CREATOR, CREATOR, CREATOR))
        self.assertIn("account_follow", self.connection.value.sql)
        self.assertIn("account_block", self.connection.value.sql)
        self.assertIn("account_status = 'active'", self.connection.value.sql)
        self.assertIn("sp.attachment_content_id = c.content_id", self.connection.value.sql)

    def test_catalogue_delivery_filters_blocked_asset_owner(self):
        self.adapter.resolve_published_asset(self.connection, ASSET, purpose="media",
            expires_in_seconds=300, feed_item=self.catalogue_item, account_id=CREATOR)
        self.assertIn("b.blocked_account_id = c.creator_account_id", self.connection.value.sql)
        self.assertEqual(self.connection.value.params[-3:], (CREATOR,CREATOR,CREATOR))

    def test_other_assets_immutable_key_is_denied(self):
        wrong = ("private/fluxhub/immutable/" + POST + "/" + HASH, *self.row[1:])
        result = self.adapter.resolve_published_asset(FakeConnection(wrong), ASSET,
            purpose="media",expires_in_seconds=300,feed_item=self.catalogue_item)
        self.assertIsNone(result)
        self.assertEqual(self.storage.urls, [])

    def test_insecure_storage_url_is_denied(self):
        self.storage.create_media_url = lambda *args, **kwargs: ("http://storage.example/private",300)
        self.assertIsNone(self.adapter.resolve_published_asset(self.connection,ASSET,
            purpose="media",expires_in_seconds=300,feed_item=self.catalogue_item))

    def test_unknown_source_type_is_denied(self):
        item = dict(self.catalogue_item, sourceType="unknown")
        url = self.adapter.resolve_published_asset(
            self.connection, ASSET, purpose="media", expires_in_seconds=300,
            feed_item=item, account_id=None,
        )
        self.assertIsNone(url)
        self.assertIsNone(self.connection.value.params)


if __name__ == "__main__":
    unittest.main()
