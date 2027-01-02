import unittest
import uuid
from datetime import datetime, timezone

from backend.mobster.owner_uploads_service import list_owner_uploads
from backend.mobster.creator_owner_uploads import list_creator_publications


class FakeCursor:
    def __init__(self, row):
        self.row = row
        self.query = None
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params):
        self.query = query
        self.params = params

    def fetchall(self):
        return [self.row]


class FakeConnection:
    def __init__(self, row):
        self.cursor_value = FakeCursor(row)

    def cursor(self):
        return self.cursor_value


class OwnerUploadServiceTests(unittest.TestCase):
    def test_owner_asset_visibility_is_returned_for_post_eligibility(self):
        upload_id = uuid.uuid4()
        content_id = uuid.uuid4()
        creator_id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        row = (
            upload_id, content_id, "clip.mp4", "video/mp4", 1024, "verified",
            now, now, None, "video", "published", "cleared", "approved",
            "clean", "available", "public", "accepted", 21154, True,
        )
        connection = FakeConnection(row)
        result = list_owner_uploads(connection, creator_id)
        self.assertIn("COALESCE(c.mime_type, u.declared_mime_type)", connection.cursor_value.query)
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["items"][0]["visibility"], "public")
        self.assertEqual(result["items"][0]["contentId"], str(content_id))
        self.assertTrue(result["items"][0]["isShort"])
        self.assertEqual(result["items"][0]["durationMs"], 21154)


    def test_creator_cloud_uploaded_short_preserves_flag(self):
        upload_id, content_id, owner = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        now = datetime.now(timezone.utc)
        row = (upload_id,content_id,"clip.mp4","video/mp4",1024,"published",
               now,now,None,"video","published","cleared","approved","clean",
               "available","public","accepted",21154,True)
        result = list_creator_publications(FakeConnection(row), owner, limit=20)[0]
        self.assertTrue(result["isShort"])
        self.assertEqual(result["durationMs"],21154)


if __name__ == "__main__":
    unittest.main()
