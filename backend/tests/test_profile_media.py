import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from backend.mobster.profile_media import list_profile_media
from backend.tests.test_native_posts_postgres import PostDatabase, uid

OWNER = "11111111-1111-4111-8111-111111111111"
TARGET = "22222222-2222-4222-8222-222222222222"


class ProfileMediaUnit(unittest.TestCase):
    def test_invalid_cursor_or_tab_fails_before_database_read(self):
        db = MagicMock()
        for options in (dict(tab="all"), dict(limit=0), dict(cursor="invalid"), dict(cursor="2026-12-28|"+OWNER)):
            with self.assertRaises(ValueError):
                list_profile_media(db, OWNER, TARGET, **options)
        db.cursor.assert_not_called()

    @patch("backend.mobster.profile_media.annotate_posts")
    def test_server_projection_and_cursor(self, annotate):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=(TARGET,"creator","Creator","",False)
        stamp=datetime(2026,12,28,tzinfo=timezone.utc)
        first, second=uid(), uid()
        cur.fetchall.return_value=[(first, True, stamp, "video", "Clip", "", "public",
            "published","approved",None,20000,True),
            (second, True, stamp,"video","Next","","public","published","approved",None,10000,True)]
        page=list_profile_media(db,OWNER,TARGET,tab="reels",limit=1)
        self.assertEqual(page["items"][0]["assetId"],first)
        self.assertEqual(page["items"][0]["creatorId"],TARGET)
        self.assertTrue(page["items"][0]["isShort"])
        self.assertEqual(page["nextCursor"],stamp.isoformat()+"|"+first)
        sql, args=cur.execute.call_args.args
        self.assertIn("ci.is_short",sql)
        self.assertIn("c.is_short",sql)
        self.assertIn("mobster_profile_avatar",sql)
        self.assertIn("account_block",sql)
        self.assertEqual(args,[TARGET,OWNER,OWNER,TARGET,OWNER,OWNER,2])
        annotate.assert_called_once_with(db,OWNER,page["items"])


class ProfileMediaPostgres(PostDatabase):
    def asset(self, kind, *, owner=None, short=False, duration=0, state="published", visibility="public"):
        cid=uid()
        self.db.execute("""INSERT INTO content_item
            (content_id,creator_account_id,media_type,mime_type,title,visibility,publication_state,
             rights_state,moderation_state,safety_state,availability_state,published_at,is_short,duration_ms)
             VALUES (%s,%s,%s,%s,'fixture',%s,%s,'cleared','approved','unscanned','available',now(),%s,%s)""",
            (cid,owner or self.author,kind,dict(image="image/jpeg",video="video/mp4",audio="audio/mpeg")[kind],
             visibility,state,short,duration))
        return cid

    def post(self, kind="text", asset=None, visibility="public"):
        return self.repo.create_social_post(self.author,idempotency_key=uid(),post_type=kind,
            body="Fixture caption",attachment_content_id=asset,visibility=visibility)["postId"]

    def all_items(self, viewer, tab, limit=1):
        cursor=None
        ids=[]
        for _ in range(30):
            page=list_profile_media(self.db,viewer,self.author,tab=tab,limit=limit,cursor=cursor)
            ids.extend(row.get("postId") or row["assetId"] for row in page["items"])
            cursor=page["nextCursor"]
            if not cursor: return ids
        self.fail("profile cursor must terminate")

    def test_classified_profile_tabs_preserve_private_boundary_and_dedup(self):
        text=self.post()
        private=self.post(visibility="private")
        short=self.asset("video",short=True,duration=21154)
        long=self.asset("video",short=False,duration=360000)
        # Old flag alone must not place a long-duration video in Reels.
        old_long=self.asset("video",short=True,duration=360000)
        cover=self.asset("image")
        image_post=self.post("image",cover)
        image=self.asset("image")
        song=self.asset("audio")
        hidden=self.asset("image",visibility="private")
        avatar=self.asset("image")
        self.db.execute("INSERT INTO mobster_profile_avatar(account_id,asset_id) VALUES (%s,%s)",
                        (self.author,avatar))
        staged=self.asset("image")
        self.db.execute("UPDATE content_item SET post_job=%s WHERE content_id=%s",(uid(),staged))
        removed=self.asset("image")
        self.db.execute("UPDATE content_item SET deleted_at=now() WHERE content_id=%s",(removed,))
        self.asset("audio",state="draft")
        self.asset("image",owner=self.viewer)
        short_post_asset=self.asset("video",short=True,duration=21000)
        short_post=self.post("video",short_post_asset)
        for viewer in (self.author, self.viewer):
            posts=self.all_items(viewer,"posts")
            self.assertCountEqual(posts,[text,long,old_long,image_post,short_post]+([private] if viewer==self.author else []))
            self.assertCountEqual(self.all_items(viewer,"reels"),[short,short_post])
            self.assertCountEqual(self.all_items(viewer,"images"),[image_post,image])
            self.assertEqual(self.all_items(viewer,"songs"),[song])
            self.assertNotIn(hidden,posts)
        from backend.mobster.relationship_service import public_profile
        from backend.mobster.creator_profile_service import get_account_profile
        expected_public={text,long,old_long,image_post,short_post,short,image,song}
        self.assertEqual(public_profile(self.db,self.viewer,self.author)["publishedCount"],len(expected_public))
        self.assertEqual(public_profile(self.db,self.author,self.author)["publishedCount"],len(expected_public))
        self.assertEqual(get_account_profile(self.db,self.author)["publishedCount"],len(expected_public))
        self.db.execute("INSERT INTO account_block(blocker_account_id,blocked_account_id) VALUES (%s,%s)",
                        (self.author,self.viewer))
        with self.assertRaises(ValueError):
            list_profile_media(self.db,self.viewer,self.author)
