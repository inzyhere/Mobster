import unittest
import uuid
from unittest.mock import MagicMock,patch

from backend.mobster.hls_delivery import issue_token,read_token,manifest,serve,segment_url,ready_package,PREFIX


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

    def test_ready_package_requires_exact_complete_inventory_in_one_read(self):
        from backend.mobster.hls_package_storage import inventory_rows
        db = MagicMock()
        cur = db.cursor.return_value.__enter__.return_value
        inventory = fixture()
        entries = [list(row) for row in inventory_rows(inventory)]
        cur.fetchone.return_value = (self.pid, inventory, inventory["totalBytes"], entries)
        self.assertEqual(ready_package(db,self.asset,"a"*64,"source-version",self.viewer),
                         {"packageId":self.pid,"inventory":inventory})
        cur.execute.assert_called_once()
        sql, params = cur.execute.call_args.args
        self.assertIn("CROSS JOIN LATERAL",sql)
        self.assertIn("object_version IS NOT NULL AND deleted_at IS NULL",sql)
        self.assertEqual(params,(self.viewer,self.asset,"a"*64,"source-version"))
        for invalid in (entries[:-1], entries + [["extra",1,"b"*64]],
                        [[entries[0][0],entries[0][1],"b"*64],*entries[1:]]):
            cur.fetchone.return_value = (self.pid,inventory,inventory["totalBytes"],invalid)
            self.assertIsNone(ready_package(db,self.asset,"a"*64,"source-version",self.viewer))
        cur.fetchone.return_value = (self.pid,inventory,inventory["totalBytes"]-1,entries)
        self.assertIsNone(ready_package(db,self.asset,"a"*64,"source-version",self.viewer))

    def test_expiring_segment_skips_all_database_and_storage_work(self):
        db,storage=MagicMock(),MagicMock()
        with patch("backend.mobster.hls_delivery.time.time",return_value=1000):
            self.assertIsNone(segment_url(db,storage,self.pid,"144/seg000.ts",1059))
        db.cursor.assert_not_called()
        storage.get_object_version.assert_not_called()
        storage.create_media_url.assert_not_called()

    def test_segment_expiry_rechecked_after_signing(self):
        db,storage=MagicMock(),MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value=("a"*64,"v1")
        storage.get_object_version.return_value="v1"
        storage.create_media_url.return_value=("https://storage.example/segment",60)
        with patch("backend.mobster.hls_delivery.time.time",side_effect=[1000,1000,1002]):
            self.assertIsNone(segment_url(db,storage,self.pid,"144/seg000.ts",1061))

    def test_expiring_segment_route_never_opens_database(self):
        api=MagicMock(cursor_secret=self.secret)
        start=MagicMock()
        token=issue_token(self.secret,self.pid,self.asset,self.viewer,self.item,now=1000)
        env={"PATH_INFO":PREFIX+token+"/144/seg000.ts","REQUEST_METHOD":"GET"}
        with patch("backend.mobster.hls_delivery.origin",return_value="https://api.example"), \
             patch("backend.mobster.hls_delivery.time.time",return_value=1241):
            self.assertEqual(serve(api,env,start),[b""])
        self.assertEqual(start.call_args.args[0],"404 Not Found")
        api.connection_factory.assert_not_called()
        api.media_delivery.resolve_published_asset.assert_not_called()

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
