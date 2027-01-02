"""Contract tests for Mobster PostgreSQL feed persistence adapter."""
import hashlib
import json
import unittest
from datetime import datetime, timezone

from backend.mobster.feed_repository import (
    IdempotencyConflict, InvalidFeedCursor, InvalidFeedSession, PostgresFeedRepository,
    recent_ranking_events_query,
)


class _FakeCursor:
    def __init__(self, connection):
        self.connection = connection
        self.rowcount = 1
        self._one = None
        self._all = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params=None):
        self.connection.calls.append((query, params))
        if "FROM feed_session" in query:
            self._one = ("session-1", self.connection.session_account_id) if self.connection.session_account_active else None
        elif "INSERT INTO feed_session" in query and "FROM fluxhub_account" in query:
            self.rowcount = 1 if self.connection.session_account_active else 0
        elif "FROM social_post_idempotency" in query:
            self._one = self.connection.idempotency_prior
        elif "FROM feed_item_feedback f" in query or "SELECT DISTINCT ON (mapped.content_id" in query:
            self._all = self.connection.feedback_rows
        elif "SELECT reviewed_at" in query:
            self._one = (datetime(2026, 12, 3, tzinfo=timezone.utc),)
        elif "SELECT c.content_id" in query:
            self._all = self.connection.moderation_queue_rows
        elif "SELECT c.creator_account_id" in query:
            self._one = self.connection.moderation_post
        elif "INSERT INTO social_post_moderation_review" in query:
            self._one = (datetime(2026, 12, 3, tzinfo=timezone.utc),)
        elif "SELECT d.declaration_id" in query:
            self._all = self.connection.rights_queue_rows
        elif "FROM social_post_rights_declaration" in query and "WHERE d.declaration_id" in query:
            self._one = self.connection.review_declaration
        elif "FROM social_post_rights_declaration" in query and "COALESCE(MAX(declaration_version)" not in query:
            self._one = self.connection.rights_idempotency_prior
        elif "FROM fluxhub_moderator" in query:
            self._one = (1,) if self.connection.moderator_active else None
        elif "JOIN content_item ci ON ci.content_id = sp.post_id" in query:
            self._one = ("text", "pending")
        elif "COALESCE(MAX(declaration_version)" in query:
            self._one = (2,)
        elif "INSERT INTO social_post_rights_declaration" in query:
            self._one = (datetime(2026, 12, 3, tzinfo=timezone.utc),)
        elif "SELECT media_type, mime_type, duration_ms" in query:
            self._all = [("image", "image/png", 0, "unscanned", False, params[0][0], None)]
        elif "INSERT INTO social_post" in query:
            now = datetime.now(timezone.utc)
            self._one = (now, now)
        else:
            self._one = None
            self._all = []

    def fetchone(self):
        return self._one

    def fetchall(self):
        return self._all


class _FakeConnection:
    def __init__(self):
        self.calls = []
        self.commits = 0
        self.idempotency_prior = None
        self.rights_idempotency_prior = None
        self.moderator_active = True
        self.session_account_id = None
        self.session_account_active = True
        self.feedback_rows = []
        self.review_declaration = (
            "22222222-2222-4222-8222-222222222222",
            "11111111-1111-4111-8111-111111111111",
            "pending",
        )
        self.rights_queue_rows = [(
            "55555555-5555-4555-8555-555555555555",
            "22222222-2222-4222-8222-222222222222",
            "11111111-1111-4111-8111-111111111111",
            "creator", 1, "original", "", "v1",
            datetime(2026, 12, 3, tzinfo=timezone.utc),
        )]
        self.moderation_queue_rows = [(
            "22222222-2222-4222-8222-222222222222",
            "11111111-1111-4111-8111-111111111111",
            "creator", "image", "Caption", "33333333-3333-4333-8333-333333333333",
            "public", "cleared", datetime(2026, 12, 3, tzinfo=timezone.utc),
        )]
        self.moderation_post = (
            "11111111-1111-4111-8111-111111111111", "pending"
        )

    def cursor(self):
        return _FakeCursor(self)

    def commit(self):
        self.commits += 1


class FeedRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.connection = _FakeConnection()
        self.repo = PostgresFeedRepository(self.connection, b"x" * 32)

    def test_recent_ranking_events_query_account_only(self):
        query, params = recent_ranking_events_query("account", None, "home")
        self.assertEqual(params, ("account",))
        self.assertIn("WHERE account_id = %s", query)
        self.assertNotIn("feed_session_id = %s", query)
        self.assertNotIn("surface = 'music'", query)
        self.assertEqual(query.count("LIMIT 500"), 1)
        self.assertTrue(query.endswith("ORDER BY occurred_at ASC, event_row_id ASC"))

    def test_recent_ranking_events_query_guest_music(self):
        query, params = recent_ranking_events_query(None, "session", "music")
        self.assertEqual(params, ("session",))
        self.assertIn("account_id IS NULL AND feed_session_id = %s AND surface = 'music'", query)
        self.assertEqual(query.count("LIMIT 500"), 1)

    def test_recent_ranking_events_query_two_disjoint_lanes(self):
        query, params = recent_ranking_events_query("account", "session", "music")
        self.assertEqual(params, ("account", "session"))
        self.assertIn(" UNION ALL ", query)
        self.assertIn("account_id IS NULL AND feed_session_id = %s", query)
        self.assertEqual(query.count("surface = 'music'"), 2)
        self.assertEqual(query.count("LIMIT 500"), 3)
        self.assertTrue(query.endswith("ORDER BY occurred_at ASC, event_row_id ASC"))

    def test_recent_ranking_events_query_no_identity(self):
        self.assertEqual(recent_ranking_events_query(None, None, "home"), (None, ()))

    def test_ranking_profile_preserves_follow_lookup_without_session(self):
        self.repo._ranking_profile([], "account", None, "home")
        queries = [(q, p) for q, p in self.connection.calls if "FROM feed_event" in q]
        self.assertEqual(len(queries), 1)
        self.assertEqual(queries[0][1], ("account",))
        self.assertTrue(any("FROM account_follow" in q for q, _ in self.connection.calls))

    def test_cursor_is_bound_to_surface_and_filters(self):
        token = self.repo._encode_cursor(
            "home", datetime(2026, 12, 3, tzinfo=timezone.utc),
            "00000000-0000-0000-0000-000000000001", None, None,
        )
        decoded = self.repo._decode_cursor(token, "home", None, None)
        self.assertEqual(decoded["s"], "home")
        with self.assertRaises(InvalidFeedCursor):
            self.repo._decode_cursor(token, "shorts", None, None)

    def test_ranked_window_cursor_is_compact_and_scoped(self):
        import uuid
        pending = [str(uuid.UUID(int=i)) for i in range(1, 81)]
        token = self.repo._encode_cursor("home", datetime(2026, 12, 3, tzinfo=timezone.utc),
            pending[-1], None, None, pending=pending, older=True)
        self.assertLess(len(token), 4096)
        decoded = self.repo._decode_cursor(token, "home", None, None)
        self.assertEqual(decoded["pending"], pending)
        self.assertTrue(decoded["o"])
        with self.assertRaises(InvalidFeedCursor):
            self.repo._decode_cursor(token, "shorts", None, None)

    def test_ranked_window_drains_before_advancing_boundary(self):
        import uuid
        from unittest.mock import patch
        ids = [str(uuid.UUID(int=i)) for i in range(9, 0, -1)]
        published = datetime(2026, 12, 3, tzinfo=timezone.utc)
        creator = str(uuid.UUID(int=99))
        rows = [(key, creator, "creator", "catalogue_asset", "video", "video/mp4",
                 key, "", "en", 60000, True, 0, 0., 0., False, published, [], [], None)
                for key in ids]
        connection = self.connection

        class WindowCursor(_FakeCursor):
            def execute(self, query, params=None):
                if "LEFT JOIN social_post sp" in query and "SELECT c.content_id" in query:
                    self.connection.calls.append((query, params))
                    pending = params[2]
                    boundary = params[8]
                    available = [row for row in rows if
                                 (row[0] in pending if pending else not boundary or row[0] < boundary)]
                    self._all = available[:params[-1]]
                else:
                    super().execute(query, params)

        with patch.object(connection, "cursor", side_effect=lambda: WindowCursor(connection)), \
             patch("backend.mobster.feed_repository.ranking_service.rank_feed_candidates",
                   side_effect=lambda candidates, *args, **kwargs: list(reversed(candidates))):
            cursor = None
            served = []
            token = None
            for _ in range(6):
                page = self.repo.get_ranked_feed(token, limit=2, cursor=cursor)
                token = page["feedSessionToken"]
                served.extend(item["contentId"] for item in page["items"])
                cursor = page["nextCursor"]
                if not cursor:
                    break
        self.assertEqual(len(served), len(ids))
        self.assertEqual(set(served), set(ids))
        self.assertEqual(served[:2], [ids[5], ids[4]])
        self.assertIsNone(cursor)

    def test_native_music_relevance_cursor_preserves_tier_and_scope(self):
        token=self.repo._encode_cursor("music-relevance-v1:test",
            datetime(2026,12,3,tzinfo=timezone.utc),
            "00000000-0000-0000-0000-000000000001",None,None,relevance_tier=4)
        self.assertEqual(self.repo._decode_cursor(token,"music-relevance-v1:test",None,None)["r"],4)
        with self.assertRaises(InvalidFeedCursor):
            self.repo._decode_cursor(token,"ranked-v2:test",None,None)
        with self.assertRaises(ValueError):
            self.repo._encode_cursor("music-relevance-v1:test",datetime.now(timezone.utc),
                "00000000-0000-0000-0000-000000000001",None,None,relevance_tier=0)

    def test_native_music_query_orders_by_relevance_before_limit(self):
        self.repo.get_ranked_feed("x"*43,surface="music",music_query="jazz")
        query,params=next((q,p) for q,p in self.connection.calls
            if "LEFT JOIN social_post sp" in q and "SELECT c.content_id" in q)
        self.assertEqual(query.count("%s"),len(params))
        self.assertEqual(params[0],"jazz")
        self.assertIn("search_rank.tier > 0",query)
        self.assertIn("ORDER BY search_rank.tier DESC, c.published_at DESC, c.content_id DESC",query)
        self.assertIn("account_block",query)

    def test_cursor_signature_detects_tampering(self):
        token = self.repo._encode_cursor(
            "home", datetime(2026, 12, 3, tzinfo=timezone.utc),
            "00000000-0000-0000-0000-000000000001", None, None,
        )
        tampered = token[:-2] + ("AA" if token[-2:] != "AA" else "BB")
        with self.assertRaises(InvalidFeedCursor):
            self.repo._decode_cursor(tampered, "home", None, None)

    def test_session_token_is_hashed_before_database_insert(self):
        result = self.repo.issue_feed_session(ttl_seconds=3600)
        self.assertTrue(result["feedSessionToken"])
        query, params = self.connection.calls[0]
        self.assertIn("token_sha256", query)
        self.assertNotEqual(params[2], result["feedSessionToken"].encode())
        self.assertEqual(len(params[2]), 32)
        self.assertEqual(self.connection.commits, 0)

    def test_session_lookup_uses_sha256_digest(self):
        self.repo._resolve_session("this-is-a-valid-test-token")
        query, params = self.connection.calls[0]
        self.assertIn("token_sha256 = %s", query)
        self.assertEqual(len(params[0]), 32)
        self.assertIn("f.account_id IS NULL OR EXISTS",query)
        self.assertIn("a.account_status='active'",query)

    def test_inactive_account_cannot_issue_or_resolve_bound_feed_session(self):
        account="11111111-1111-4111-8111-111111111111"
        self.connection.session_account_id=account
        self.connection.session_account_active=False
        with self.assertRaises(InvalidFeedSession):self.repo.issue_feed_session(account_id=account)
        sql,params=self.connection.calls[-1]
        self.assertIn("a.account_status='active'",sql)
        self.assertEqual(params[-1],account)
        with self.assertRaises(InvalidFeedSession):self.repo._resolve_session("this-is-a-valid-test-token")
        self.connection.session_account_id=None
        # Anonymous issuance is unaffected and no account predicate is used.
        self.assertTrue(self.repo.issue_feed_session()["feedSessionToken"])

    def test_event_ingestion_requires_server_recorded_exposure(self):
        result = self.repo.ingest_events("this-is-a-valid-test-token", [{
            "eventId": "event-00000001",
            "contentId": "00000000-0000-0000-0000-000000000001",
            "eventType": "image_open",
            "occurredAt": datetime.now(timezone.utc).isoformat(),
        }])
        insert_query = next(q for q, _ in self.connection.calls if "INSERT INTO feed_event" in q)
        self.assertIn("feed_session_item exposure", insert_query)
        self.assertIn("c.media_type = 'image'", insert_query)
        self.assertEqual(result["accepted"], 1)

    def test_anonymous_like_and_save_events_are_session_scoped(self):
        result = self.repo.ingest_events("this-is-a-valid-test-token", [
            {
                "eventId": "event-like-0001",
                "contentId": "00000000-0000-0000-0000-000000000001",
                "eventType": "like",
                "occurredAt": datetime.now(timezone.utc).isoformat(),
            },
            {
                "eventId": "event-save-0001",
                "contentId": "00000000-0000-0000-0000-000000000001",
                "eventType": "save",
                "occurredAt": datetime.now(timezone.utc).isoformat(),
            },
        ])
        self.assertEqual(result["accepted"], 2)
        self.assertFalse(any(
            "INSERT INTO feed_item_feedback" in query
            for query, _ in self.connection.calls
        ))

    def test_authenticated_like_and_save_events_update_account_feedback(self):
        account_id = "11111111-1111-4111-8111-111111111111"
        self.connection.session_account_id = account_id
        result = self.repo.ingest_events(
            "this-is-a-valid-test-token",
            [
                {
                    "eventId": "event-like-0002",
                    "contentId": "00000000-0000-0000-0000-000000000001",
                    "eventType": "like",
                    "occurredAt": datetime.now(timezone.utc).isoformat(),
                },
                {
                    "eventId": "event-save-0002",
                    "contentId": "00000000-0000-0000-0000-000000000001",
                    "eventType": "save",
                    "occurredAt": datetime.now(timezone.utc).isoformat(),
                },
            ],
            expected_account_id=account_id,
        )
        self.assertEqual(result["accepted"], 2)
        feedback_queries = [
            (query, params) for query, params in self.connection.calls
            if "INSERT INTO feed_item_feedback" in query
        ]
        self.assertEqual(len(feedback_queries), 2)
        self.assertEqual([params[2] for _, params in feedback_queries], ["like", "save"])
        self.assertTrue(all(params[0] == account_id and params[3] is True
                            for _, params in feedback_queries))

    def test_anonymous_feedback_state_is_scoped_to_the_current_feed_session(self):
        content_id = "00000000-0000-0000-0000-000000000001"
        self.connection.feedback_rows = [
            (content_id, "like", True),
            (content_id, "save", True),
        ]
        result = self.repo.get_feedback_state(
            "this-is-a-valid-test-token", [content_id]
        )
        self.assertEqual(result["items"], [{
            "contentId": content_id, "liked": True, "disliked": False,
            "saved": True, "notInterested": False,
        }])
        query = next(
            query for query, _ in self.connection.calls
            if "SELECT DISTINCT ON (mapped.content_id" in query
        )
        self.assertIn("feed_session_item exposure", query)

    def test_authenticated_feedback_state_reads_account_persistence(self):
        account_id = "11111111-1111-4111-8111-111111111111"
        content_id = "00000000-0000-0000-0000-000000000001"
        self.connection.session_account_id = account_id
        self.connection.feedback_rows = [
            (content_id, "dislike", True),
            (content_id, "save", False),
        ]
        result = self.repo.get_feedback_state(
            "this-is-a-valid-test-token", [content_id],
            expected_account_id=account_id,
        )
        self.assertEqual(result["items"][0]["disliked"], True)
        self.assertEqual(result["items"][0]["saved"], False)
        query = next(
            query for query, _ in self.connection.calls
            if "FROM feed_item_feedback f" in query
        )
        self.assertIn("f.account_id = %s", query)
        self.assertIn("feed_session_item exposure", query)

    def test_same_social_post_idempotency_key_returns_existing_post(self):
        account_id = "11111111-1111-4111-8111-111111111111"
        request_digest = hashlib.sha256(json.dumps({
            "postType": "text", "body": "A test post",
            "attachmentContentId": None, "visibility": "public",
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")).digest()
        now = datetime(2026, 12, 3, tzinfo=timezone.utc)
        self.connection.idempotency_prior = (
            request_digest, "22222222-2222-4222-8222-222222222222",
            "text", "A test post", None, "public", "published",
            "pending", "pending", now, now,
        )
        result = self.repo.create_social_post(
            account_id, idempotency_key="text-post-create-0001",
            post_type="text", body="A test post", visibility="public"
        )
        self.assertEqual(result["postId"], "22222222-2222-4222-8222-222222222222")
        self.assertEqual(result["createdAt"], now.isoformat())
        self.assertFalse(any("INSERT INTO content_item" in query for query, _ in self.connection.calls))

    def test_reused_social_post_idempotency_key_with_different_body_conflicts(self):
        self.connection.idempotency_prior = (
            b"x" * 32, "22222222-2222-4222-8222-222222222222",
            "text", "Original", None, "public", "published",
            "pending", "pending", datetime.now(timezone.utc), datetime.now(timezone.utc),
        )
        with self.assertRaises(IdempotencyConflict):
            self.repo.create_social_post(
                "11111111-1111-4111-8111-111111111111",
                idempotency_key="text-post-create-0001",
                post_type="text", body="Different", visibility="public"
            )

    def test_rights_declaration_is_pending_and_does_not_clear_content_rights(self):
        result = self.repo.submit_social_post_rights_declaration(
            "11111111-1111-4111-8111-111111111111",
            "22222222-2222-4222-8222-222222222222",
            idempotency_key="rights-declaration-0001",
            rights_basis="licensed",
            rights_detail="Permission from owner",
            statement_version="v1",
            attested=True,
        )
        self.assertEqual(result["reviewState"], "pending")
        self.assertEqual(result["declarationVersion"], 2)
        self.assertTrue(any(
            "rights-post:" in str(params)
            for query, params in self.connection.calls
            if "pg_advisory_xact_lock" in query
        ))
        self.assertFalse(any(
            "UPDATE content_item" in query for query, _ in self.connection.calls
        ))
        insert = next(
            query for query, _ in self.connection.calls
            if "INSERT INTO social_post_rights_declaration" in query
        )
        self.assertIn("attested", insert)

    def test_rights_declaration_requires_explicit_attestation(self):
        with self.assertRaises(ValueError):
            self.repo.submit_social_post_rights_declaration(
                "11111111-1111-4111-8111-111111111111",
                "22222222-2222-4222-8222-222222222222",
                idempotency_key="rights-declaration-0001",
                rights_basis="original",
                statement_version="v1",
                attested=False,
            )

    def test_rights_declaration_idempotent_replay_returns_same_record(self):
        digest = hashlib.sha256(json.dumps({
            "postId": "22222222-2222-4222-8222-222222222222",
            "rightsBasis": "original", "rightsDetail": "",
            "statementVersion": "v1", "attested": True,
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")).digest()
        now = datetime(2026, 12, 3, tzinfo=timezone.utc)
        self.connection.rights_idempotency_prior = (
            "55555555-5555-4555-8555-555555555555", digest, 1,
            "original", "", "v1", "pending", now,
        )
        result = self.repo.submit_social_post_rights_declaration(
            "11111111-1111-4111-8111-111111111111",
            "22222222-2222-4222-8222-222222222222",
            idempotency_key="rights-declaration-0001",
            rights_basis="original", statement_version="v1", attested=True,
        )
        self.assertEqual(result["declarationId"], "55555555-5555-4555-8555-555555555555")
        self.assertFalse(any(
            "INSERT INTO social_post_rights_declaration" in query
            for query, _ in self.connection.calls
        ))

    def test_moderator_rights_queue_returns_oldest_pending_declarations(self):
        result = self.repo.list_pending_social_post_rights_declarations(
            "33333333-3333-4333-8333-333333333333", limit=10
        )
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["creatorUsername"], "creator")
        query = next(
            query for query, _ in self.connection.calls
            if "ORDER BY d.submitted_at ASC" in query
        )
        self.assertIn("WHERE d.review_state = 'pending'", query)

    def test_non_moderator_cannot_list_rights_queue(self):
        from backend.mobster.feed_repository import ModeratorAccessDenied
        self.connection.moderator_active = False
        with self.assertRaises(ModeratorAccessDenied):
            self.repo.list_pending_social_post_rights_declarations(
                "33333333-3333-4333-8333-333333333333"
            )

    def test_content_moderation_queue_returns_pending_posts(self):
        result = self.repo.list_pending_social_post_moderation(
            "33333333-3333-4333-8333-333333333333", limit=10
        )
        self.assertEqual(result["items"][0]["postType"], "image")
        self.assertEqual(result["items"][0]["creatorUsername"], "creator")
        query = next(
            query for query, _ in self.connection.calls
            if "c.moderation_state = 'pending'" in query
        )
        self.assertIn("ORDER BY c.created_at ASC", query)

    def test_content_moderator_approval_records_audit(self):
        result = self.repo.review_social_post_moderation(
            "33333333-3333-4333-8333-333333333333",
            "22222222-2222-4222-8222-222222222222",
            decision="approved",
            review_note="Passed review",
        )
        self.assertEqual(result["moderationState"], "approved")
        self.assertEqual(result["publicationState"], "published")
        self.assertTrue(any(
            "INSERT INTO social_post_moderation_review" in query
            for query, _ in self.connection.calls
        ))
        self.assertTrue(any(
            "UPDATE content_item" in query and "moderation_state = 'pending'" in query
            for query, _ in self.connection.calls
        ))

    def test_content_moderator_removal_withdraws_post(self):
        result = self.repo.review_social_post_moderation(
            "33333333-3333-4333-8333-333333333333",
            "22222222-2222-4222-8222-222222222222",
            decision="removed",
        )
        self.assertEqual(result["moderationState"], "removed")
        self.assertEqual(result["publicationState"], "withdrawn")
        self.assertTrue(any(
            "SET publication_state = 'withdrawn'" in query
            for query, _ in self.connection.calls
        ))

    def test_moderator_acceptance_clears_text_post_rights(self):
        result = self.repo.review_social_post_rights_declaration(
            "33333333-3333-4333-8333-333333333333",
            "55555555-5555-4555-8555-555555555555",
            decision="accepted",
            review_note="Evidence verified",
        )
        self.assertEqual(result["rightsState"], "cleared")
        self.assertEqual(result["reviewState"], "accepted")
        declaration_update = next(
            query for query, _ in self.connection.calls
            if "UPDATE social_post_rights_declaration" in query
        )
        content_update = next(
            query for query, _ in self.connection.calls
            if "UPDATE content_item" in query
        )
        self.assertIn("review_state = 'pending'", declaration_update)
        self.assertIn("rights_state = %s", content_update)

    def test_non_moderator_cannot_review_rights(self):
        from backend.mobster.feed_repository import ModeratorAccessDenied
        self.connection.moderator_active = False
        with self.assertRaises(ModeratorAccessDenied):
            self.repo.review_social_post_rights_declaration(
                "33333333-3333-4333-8333-333333333333",
                "55555555-5555-4555-8555-555555555555",
                decision="accepted",
            )

    def test_creator_cannot_review_own_declaration(self):
        from backend.mobster.feed_repository import ModeratorAccessDenied
        self.connection.review_declaration = (
            "22222222-2222-4222-8222-222222222222",
            "33333333-3333-4333-8333-333333333333",
            "pending",
        )
        with self.assertRaises(ModeratorAccessDenied):
            self.repo.review_social_post_rights_declaration(
                "33333333-3333-4333-8333-333333333333",
                "55555555-5555-4555-8555-555555555555",
                decision="accepted",
            )

    def test_text_post_is_visible_without_manual_preapproval(self):
        account_id = "11111111-1111-4111-8111-111111111111"
        result = self.repo.create_social_post(
            account_id, idempotency_key="text-post-create-0002", post_type="text", body="A test post", visibility="public"
        )
        self.assertEqual(result["postType"], "text")
        self.assertEqual(result["rightsState"], "cleared")
        self.assertEqual(result["moderationState"], "approved")
        self.assertEqual(result["publicationState"], "published")
        self.assertTrue(any("pg_advisory_xact_lock" in query for query, _ in self.connection.calls))
        self.assertTrue(any("INSERT INTO social_post_idempotency" in query for query, _ in self.connection.calls))
        post_insert = next(
            (query, params) for query, params in self.connection.calls
            if "INSERT INTO social_post" in query
        )
        self.assertIn("RETURNING created_at, updated_at", post_insert[0])
        content_insert = next(
            params for query, params in self.connection.calls
            if "INSERT INTO content_item" in query
        )
        self.assertEqual(content_insert[8], "cleared")

    def test_image_post_requires_verified_creator_owned_asset(self):
        account_id = "11111111-1111-4111-8111-111111111111"
        asset_id = "33333333-3333-4333-8333-333333333333"
        result = self.repo.create_social_post(
            account_id, idempotency_key="image-post-create-0001", post_type="image", body="Caption",
            attachment_content_id=asset_id, visibility="public"
        )
        self.assertEqual(result["attachmentContentId"], asset_id)
        self.assertEqual(result["rightsState"], "cleared")
        asset_query = next(
            query for query, _ in self.connection.calls
            if "SELECT media_type, mime_type, duration_ms" in query
        )
        self.assertIn("rights_state = 'cleared'", asset_query)
        self.assertIn("safety_state IN ('clean','unscanned')", asset_query)
        content_insert = next(params for query, params in self.connection.calls if "INSERT INTO content_item" in query)
        self.assertEqual(content_insert[-1], "unscanned")
        self.assertIn("creator_account_id = %s", asset_query)

    def test_text_post_rejects_empty_body(self):
        with self.assertRaises(ValueError):
            self.repo.create_social_post(
                "11111111-1111-4111-8111-111111111111",
                idempotency_key="empty-text-post-0001", post_type="text", body="  ", visibility="public"
            )

    def test_candidate_topics_hydrate_only_after_window_limit(self):
        self.repo.get_ranked_feed()
        query, params = next((q,p) for q,p in self.connection.calls
                             if "LEFT JOIN social_post sp" in q)
        self.assertTrue(query.startswith("WITH selected AS MATERIALIZED ("))
        self.assertEqual(query.count("%s"), len(params))
        self.assertLess(query.index("LIMIT %s"), query.index("CROSS JOIN LATERAL"))
        self.assertNotIn("array_agg", query[:query.index("LIMIT %s")])
        self.assertIn("WHERE cit.content_id = selected.content_id", query)
        self.assertIn("selected.attachment_content_id", query)
        self.assertTrue(query.endswith("selected.published_at DESC, selected.content_id DESC"))

    def test_music_relevance_preserved_after_bounded_topic_hydration(self):
        self.repo.get_ranked_feed("x"*43, surface="music", music_query="jazz")
        query, params = next((q,p) for q,p in self.connection.calls
                             if "LEFT JOIN social_post sp" in q)
        self.assertEqual(query.count("%s"), len(params))
        self.assertLess(query.index("search_rank.tier > 0"), query.index("LIMIT %s"))
        self.assertLess(query.index("LIMIT %s"), query.index("array_agg"))
        self.assertIn("selected.attachment_content_id, selected.tier", query)
        self.assertTrue(query.endswith("selected.tier DESC, selected.published_at DESC, selected.content_id DESC"))

    def test_feed_query_joins_public_social_post_attachment_projection(self):
        self.repo.get_ranked_feed()
        query, params = next(
            (query, params) for query, params in self.connection.calls
            if "FROM content_item c" in query and "LEFT JOIN social_post sp" in query
        )
        self.assertEqual(query.count("%s"), len(params))
        self.assertIn("sp.attachment_content_id", query)
        self.assertIn("sp.visibility IN ('public','followers')", query)
        self.assertIn("sp.publication_state = 'published'", query)
        self.assertIn("account_follow audience", query)
        self.assertIn("sp.visibility = 'followers'", query)
        self.assertIn("c.source_type = 'social_post' AND c.rights_state = 'pending'", query)

    def test_creator_suppression_is_account_scoped_and_precedes_feed_limit(self):
        owner = "11111111-1111-4111-8111-111111111111"
        self.connection.session_account_id = owner
        for surface, extra in (("home", {}), ("shorts", {}), ("topic", {"topic_id": owner}), ("music", {})):
            with self.subTest(surface=surface):
                self.connection.calls.clear()
                self.repo.get_ranked_feed("x" * 43, account_id=owner, surface=surface, **extra)
                query, params = next((q, p) for q, p in self.connection.calls
                                     if "LEFT JOIN social_post sp" in q)
                self.assertEqual(query.count("%s"), len(params))
                self.assertIn("s.account_id = %s::uuid", query)
                self.assertIn("'mobster:@id:'", query)
                self.assertLess(query.index("mobster_creator_suppression"), query.index("LIMIT %s"))
                self.assertEqual(params[-2], owner)

    def test_explicit_creator_and_music_search_do_not_apply_recommendation_suppression(self):
        owner = "11111111-1111-4111-8111-111111111111"
        self.connection.session_account_id = owner
        for surface, extra in (("creator", {"creator_id": owner}), ("music", {"music_query": "jazz"})):
            with self.subTest(surface=surface):
                self.connection.calls.clear()
                self.repo.get_ranked_feed("x" * 43, account_id=owner, surface=surface, **extra)
                query, params = next((q, p) for q, p in self.connection.calls
                                     if "LEFT JOIN social_post sp" in q)
                self.assertEqual(query.count("%s"), len(params))
                self.assertNotIn("mobster_creator_suppression", query)

    def test_media_post_rejects_wrong_asset_media_type(self):
        with self.assertRaises(ValueError):
            self.repo.create_social_post(
                "11111111-1111-4111-8111-111111111111",
                idempotency_key="wrong-media-post-0001", post_type="video", body="Caption",
                attachment_content_id="33333333-3333-4333-8333-333333333333",
                visibility="public",
            )

    def test_feed_page_starts_session_when_token_is_missing(self):
        result = self.repo.get_ranked_feed()
        self.assertTrue(result["feedSessionToken"])
        self.assertEqual(result["items"], [])
        self.assertIsNone(result["nextCursor"])

    def test_event_ingestion_rejects_session_from_another_auth_state(self):
        with self.assertRaises(InvalidFeedSession):
            self.repo.ingest_events(
                "this-is-a-valid-test-token", [{}], expected_account_id="00000000-0000-0000-0000-000000000001"
            )

    def test_feed_session_can_be_bound_to_authenticated_account(self):
        with self.assertRaises(InvalidFeedSession):
            self.repo.get_ranked_feed(
                "this-is-a-valid-test-token",
                account_id="00000000-0000-0000-0000-000000000001",
            )


if __name__ == "__main__":
    unittest.main()
