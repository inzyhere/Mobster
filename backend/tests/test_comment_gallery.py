"""Contract tests for comment gallery submission; storage/SQL integration is separate."""
import base64
import unittest
import uuid

from backend.mobster.comment_gallery import _decode, MAX_REQUEST_BYTES
from backend.mobster.comment_image import MAX_BYTES


class GalleryRequestTests(unittest.TestCase):
    def setUp(self):
        self.payload = {"postId": str(uuid.uuid4()), "commentId": str(uuid.uuid4()),
                        "body": "  caption  ", "mimeType": "image/gif",
                        "data": base64.b64encode(b"GIF89a").decode("ascii")}

    def test_request_identity_canonicalizes_caption(self):
        first = _decode(self.payload)
        self.assertEqual(first[3], "caption")
        self.assertEqual(first[5], b"GIF89a")
        self.assertEqual(first[-1], _decode(dict(self.payload, body="caption"))[-1])
        self.assertNotEqual(first[-1], _decode(dict(self.payload, body="other"))[-1])
        self.assertNotEqual(first[-1], _decode(dict(self.payload, parentId=str(uuid.uuid4())))[-1])

    def test_reply_target_is_bound_to_gallery_request(self):
        root, target = str(uuid.uuid4()), str(uuid.uuid4())
        request = dict(self.payload, parentId=root)
        self.assertNotEqual(_decode(request)[-1], _decode(dict(request, replyToId=target))[-1])
        with self.assertRaises(ValueError):
            _decode(dict(self.payload, replyToId=target))
        with self.assertRaises(ValueError):
            _decode(dict(request, replyToId=root))

    def test_attachment_only(self):
        self.assertEqual(_decode(dict(self.payload, body=""))[3], "")

    def test_rejects_unknown_fields_and_bad_payloads(self):
        for changes in ({"url": "https://example.com/a.gif"}, {"mimeType": "video/mp4"},
                        {"mimeType": []}, {"body": None}, {"body": "x"*2001},
                        {"data": "!!!"}, {"data": ""}, {"postId": "invalid"},
                        {"data": base64.b64encode(b"x"*(MAX_BYTES+1)).decode("ascii")}):
            with self.subTest(fields=list(changes)), self.assertRaises(ValueError):
                _decode(dict(self.payload, **changes))

    def test_request_limit_allows_base64_overhead(self):
        self.assertGreater(MAX_REQUEST_BYTES, MAX_BYTES * 4 / 3)


import os
from io import BytesIO
from PIL import Image
from backend.mobster.comment_gallery import submit_gallery_comment, gallery_grant
from backend.mobster.comment_service import list_comments, change_comment
from backend.mobster.migrations import apply_migrations


class MemoryStorage:
    def __init__(self):
        self.objects = {}
        self.writes = 0

    def put_comment_image(self, key, data, mime, digest):
        self.writes += 1
        version = "sha256:" + digest + ":test"
        self.objects[key] = version
        return version

    def get_object_version(self, key, digest):
        return self.objects.get(key)

    def create_media_url(self, key, mime, expires_in=60):
        return "https://example.invalid/attachment", expires_in


@unittest.skipUnless(os.getenv("MOBSTER_AUTH_TEST_DATABASE_URL"), "requires disposable PostgreSQL")
class GalleryIntegrationTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql

        self.db = psycopg.connect(os.environ["MOBSTER_AUTH_TEST_DATABASE_URL"])
        schema = sql.Identifier("gallery_" + uuid.uuid4().hex)
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.db.execute(sql.SQL("SET search_path TO {}").format(schema))
        self.db.commit()

        def clean():
            self.db.rollback()
            self.db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
            self.db.commit()
            self.db.close()

        self.addCleanup(clean)
        apply_migrations(self.db)
        self.owner, self.viewer, self.post, self.comment = [str(uuid.uuid4()) for _ in range(4)]
        for account in (self.owner,self.viewer):
            self.db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES(%s,%s)",
                            (account,"u"+account[:8]))
        self.db.execute("""INSERT INTO content_item
            (content_id,creator_account_id,media_type,mime_type,title,visibility,publication_state,
             rights_state,moderation_state,safety_state,availability_state,published_at)
            VALUES (%s,%s,'video','video/mp4','media','public','published','cleared',
                    'approved','unscanned','available',now())""", (self.post,self.viewer))
        self.db.commit()
        stream = BytesIO()
        Image.new("RGB",(12,12),"red").save(stream,format="PNG")
        self.payload = {"postId":self.post,"commentId":self.comment,"body":"",
                        "mimeType":"image/png","data":base64.b64encode(stream.getvalue()).decode()}
        self.storage = MemoryStorage()

    def test_gallery_is_private_until_approved_and_never_enters_catalogue(self):
        created = submit_gallery_comment(self.db,self.owner,self.payload,self.storage)
        self.db.commit()
        self.assertEqual(created, {"commentId":self.comment,"state":"pending"})
        self.assertEqual(submit_gallery_comment(self.db,self.owner,self.payload,self.storage), created)
        self.assertEqual(self.storage.writes,1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM content_item").fetchone()[0],1)
        self.assertEqual(list_comments(self.db,self.owner,self.post)["items"][0]["attachment"]["source"],
                         "comment_gallery")
        self.assertFalse(list_comments(self.db,self.viewer,self.post)["items"])
        self.assertEqual(gallery_grant(self.db,self.owner,self.comment,self.storage)["mediaType"],"image")
        with self.assertRaises(ValueError):
            gallery_grant(self.db,self.viewer,self.comment,self.storage)
        with self.assertRaises(ValueError):
            submit_gallery_comment(self.db,self.owner,dict(self.payload,body="changed"),self.storage)
        self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s",(self.comment,))
        self.assertEqual(gallery_grant(self.db,self.viewer,self.comment,self.storage)["assetId"],self.comment)
        change_comment(self.db,self.owner,{"action":"remove","commentId":self.comment})
        with self.assertRaises(ValueError):
            gallery_grant(self.db,self.viewer,self.comment,self.storage)
        self.assertFalse(list_comments(self.db,self.owner,self.post)["items"])


    def test_moderation_preview_requires_independent_permission(self):
        from backend.mobster.comment_gallery import moderator_attachment_grant
        from backend.mobster.feed_repository import ModeratorAccessDenied
        submit_gallery_comment(self.db,self.owner,self.payload,self.storage)
        self.db.commit()
        with self.assertRaises(ModeratorAccessDenied):
            moderator_attachment_grant(self.db,self.viewer,self.comment,{},self.storage,None)


    def test_gallery_reservation_blocks_conflicting_text_submission(self):
        class FailingStorage(MemoryStorage):
            def put_comment_image(self, *args):
                raise OSError("temporary storage outage")
        from backend.mobster.upload_service import UploadStorageUnavailable
        with self.assertRaises(UploadStorageUnavailable):
            submit_gallery_comment(self.db,self.owner,self.payload,FailingStorage())
        self.db.rollback()
        with self.assertRaises(ValueError):
            change_comment(self.db,self.owner,{"action":"create","postId":self.post,
                "commentId":self.comment,"body":"Conflicting text"})
        self.db.rollback()
        self.assertEqual(submit_gallery_comment(self.db,self.owner,self.payload,self.storage)["state"],"pending")
