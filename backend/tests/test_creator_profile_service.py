import unittest
import uuid
from datetime import datetime, timezone

from backend.mobster.creator_profile_service import get_account_profile, update_account_profile


class FakeCursor:
    def __init__(self, profile_row, posts):
        self.profile_row = profile_row
        self.posts = posts
        self.calls = 0
        self.query = ""
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params):
        self.query = query
        self.queries.append(query)
        self.calls += 1

    def fetchone(self):
        if self.query.strip().startswith("SELECT c.content_id FROM mobster_profile_avatar"):
            return None
        return self.profile_row

    def fetchall(self):
        return self.posts


class FakeConnection:
    def __init__(self, profile_row, posts=()):
        self.cursor_value = FakeCursor(profile_row, posts)

    def cursor(self):
        return self.cursor_value


class CreatorProfileServiceTests(unittest.TestCase):
    def test_profile_returns_publication_and_social_counts(self):
        account_id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        post_id = uuid.uuid4()
        row = (account_id, "creator_1", "Creator One", "Hello world", None,
               now, 12, 8, 3)
        post = (post_id, "My first video", "video", "video/mp4", 12000,
                now, 99, False)
        result = get_account_profile(FakeConnection(row, [post]), account_id)
        self.assertIsNone(result["avatarAssetId"])
        self.assertEqual(result["username"], "creator_1")
        self.assertEqual(result["displayName"], "Creator One")
        self.assertEqual(result["followerCount"], 12)
        self.assertEqual(result["publishedCount"], 3)
        self.assertEqual(result["posts"][0]["contentId"], str(post_id))
        self.assertEqual(result["posts"][0]["viewCount"], 99)

    def test_header_projection_omits_legacy_urls_and_skips_post_list_query(self):
        account_id = uuid.uuid4()
        row = (account_id, "creator_1", "Creator One", "Hello", "https://private.invalid?secret=x",
               datetime.now(timezone.utc), 12, 8, 3)
        conn = FakeConnection(row)
        result = get_account_profile(conn, account_id, header_only=True)
        self.assertEqual(conn.cursor_value.calls, 2)  # header totals + avatar lookup, no posts
        sql = conn.cursor_value.queries[0]
        self.assertEqual(sql.count("member.account_status='active'"), 2)
        self.assertEqual(sql.count("b.blocker_account_id=a.account_id"), 2)
        self.assertEqual(sql.count("b.blocked_account_id=a.account_id"), 2)
        self.assertEqual(result["publishedCount"], 3)
        self.assertNotIn("avatarUrl", result)
        self.assertNotIn("posts", result)
        self.assertNotIn("createdAt", result)

    def test_profile_update_rejects_oversized_fields(self):
        with self.assertRaises(ValueError):
            update_account_profile(FakeConnection(None), uuid.uuid4(),
                                   display_name="x" * 81, bio="")

    def test_profile_update_rejects_non_string_fields(self):
        with self.assertRaises(ValueError):
            update_account_profile(FakeConnection(None), uuid.uuid4(),
                                   display_name=None, bio="")


if __name__ == "__main__":
    unittest.main()
