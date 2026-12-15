import unittest
import uuid
from unittest.mock import MagicMock,patch

from backend.mobster.hls_delivery import issue_token,read_token,manifest,serve,segment_url,PREFIX


def fixture():
    info={"sizeBytes":10,"sha256":"a"*64}
    return {"master":info,"variants":[
        {"quality":q,"width":q*2,"height":q,"bandwidth":100000*q//144,
         "playlist":info,"segments":[dict(info,name="seg000.ts",duration=4.0)]}
        for q in (144,240)],"totalBytes":50}


class HlsDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.secret=b"x"*32
        self.pid,self.asset,self.viewer=(str(uuid.uuid4()) for _ in range(3))
        self.item={"sourceType":"catalogue_asset","contentId":self.asset,"mediaType":"video"}

    def test_capability_scope_and_expiry(self):
        token=issue_token(self.secret,self.pid,self.asset,self.viewer,self.item,now=1000)
        self.assertEqual(read_token(self.secret,token,now=1001),
            (self.pid,self.asset,self.viewer,self.item,1300))
        for invalid in (token+"a",("A" if token[0]!="A" else "B")+token[1:]):
            with self.assertRaises(ValueError):
                read_token(self.secret,invalid,now=1001)
        with self.assertRaises(ValueError):
            read_token(self.secret,token,now=1300)
        with self.assertRaises(ValueError):
            read_token(b"y"*32,token,now=1001)

    def test_relative_manifest_references(self):
        inventory=fixture()
        master=manifest(inventory,"master.m3u8").decode()
        self.assertIn("144/index.m3u8",master)
        self.assertIn("240/index.m3u8",master)
        self.assertNotIn("https:",master)
        variant=manifest(inventory,"144/index.m3u8").decode()
        self.assertIn("#EXT-X-TARGETDURATION:4",variant)
        self.assertIn("seg000.ts",variant)
        self.assertTrue(variant.endswith("#EXT-X-ENDLIST\n"))
        inventory["variants"][0]["segments"][0]["name"]="../secret.ts"
        with self.assertRaises(ValueError):
            manifest(inventory,"master.m3u8")

    def test_segment_version_and_parent_expiry(self):
        db,storage=MagicMock(),MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value=("a"*64,"v1")
        storage.get_object_version.return_value="v2"
        with patch("backend.mobster.hls_delivery.time.time",return_value=1000):
            self.assertIsNone(segment_url(db,storage,self.pid,"144/seg000.ts",1300))
            storage.create_media_url.assert_not_called()
            storage.get_object_version.return_value="v1"
            self.assertIsNone(segment_url(db,storage,self.pid,"144/seg000.ts",1059))
            storage.create_media_url.assert_not_called()
            storage.create_media_url.return_value=("https://storage.example/segment",60)
            self.assertEqual(segment_url(db,storage,self.pid,"144/seg000.ts",1300),
                             "https://storage.example/segment")

    def test_each_manifest_rechecks_original_authorization(self):
        api=MagicMock(cursor_secret=self.secret)
        start=MagicMock()
        token=issue_token(self.secret,self.pid,self.asset,self.viewer,self.item,now=1000)
        env={"PATH_INFO":PREFIX+token+"/master.m3u8","REQUEST_METHOD":"GET"}
        with patch("backend.mobster.hls_delivery.origin",return_value="https://api.example"), \
             patch("backend.mobster.hls_delivery.time.time",return_value=1001):
            api.media_delivery.resolve_published_asset.return_value=None
            self.assertEqual(serve(api,env,start),[b""])
            self.assertEqual(start.call_args.args[0],"404 Not Found")
            api.media_delivery.resolve_published_asset.return_value={"packageId":self.pid,"inventory":fixture()}
            self.assertIn(b"#EXTM3U",serve(api,env,start)[0])
            self.assertEqual(start.call_args.args[0],"200 OK")
            self.assertEqual(api.media_delivery.resolve_published_asset.call_count,2)
            self.assertEqual(api.media_delivery.resolve_published_asset.call_args.kwargs["account_id"],self.viewer)
            self.assertEqual(api.media_delivery.resolve_published_asset.call_args.kwargs["feed_item"],self.item)
