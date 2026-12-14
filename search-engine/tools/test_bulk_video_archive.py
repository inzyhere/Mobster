import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch,MagicMock
from bulk_video_archive import build_manifest, archive_candidates, bootstrap

class BulkArchiveTests(unittest.TestCase):
    def test_manifest_budget_and_navigation(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            source=root/"input.parquet"
            source.touch()
            result=MagicMock(stdout="url,filename,offset,length\nhttps://a.org/watch/1,crawl-data/a.warc.gz,0,800000\nhttps://b.org/watch/2,crawl-data/b.warc.gz,0,800000\nhttps://a.org/search/videos/3,crawl-data/a.warc.gz,1,10\n")
            with patch("bulk_video_archive.shutil.which",return_value="/duckdb"):
                report=build_manifest([source],root/"records.csv",max_mib=1,run=lambda *a,**k:result)
            self.assertEqual(report["references"],1)
            self.assertEqual(report["compressed_bytes"],800000)

    def test_archive_candidates_not_publication(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"manifest.json").write_text(json.dumps({"kind":"crawler_video_snapshot_manifest","admission":"primary-video-v1","shards":1}))
            (root/"part-000000.json").write_text(json.dumps({"admission":"primary-video-v1","records":[
                {"url":"https://a.org/watch/1","title":"Cooking lesson","thumbnail":"https://a.org/thumb.jpg"},
                {"url":"https://a.org/search/videos/2","title":"Search results","thumbnail":"https://a.org/thumb.jpg"}]}))
            self.assertEqual(archive_candidates(root),["https://a.org/watch/1"])

    def test_partial_import_preserves_manifest_and_defers_retry(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"records.csv").write_text("existing immutable manifest")
            calls=[]
            def fail(*a,**kw):
                calls.append(a)
                raise subprocess.CalledProcessError(1,a[0])
            with patch("bulk_video_archive.subprocess.run",side_effect=fail), patch("bulk_video_archive.shutil.disk_usage") as disk:
                disk.return_value.free=1024**3
                self.assertEqual(bootstrap([],root,"node",allow_partial=True),[])
                self.assertEqual(bootstrap([],root,"node",allow_partial=True),[])
            self.assertEqual(len(calls),1)
            self.assertFalse((root/"archive-video-seeds.txt").exists())
            self.assertEqual(json.loads((root/"archive-progress.json").read_text())["status"],"deferred")
            self.assertEqual((root/"records.csv").read_text(),"existing immutable manifest")
