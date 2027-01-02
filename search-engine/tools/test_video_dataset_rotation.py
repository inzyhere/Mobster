import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from video_dataset_rotation import rotate

class DatasetRotationTests(unittest.TestCase):
    def test_rotation_excludes_completed_and_reuses_checkpoint(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            calls=[]
            def download(crawl,directory,**kw):
                calls.append(set(kw["excluded"]))
                name=f"part-{len(calls)}.parquet"
                (directory/name).write_bytes(b"PAR1PAR1")
                return {"partitions":[{"source":"https://data.commoncrawl.org/"+name,
                                       "file":name,"bytes":8}]}
            def extract(*args): return [("https://example.org/watch/1","example.org")]
            with patch("video_dataset_rotation.shutil.which",return_value="/duckdb"), \
                 patch("video_dataset_rotation.shutil.disk_usage") as disk:
                disk.return_value.free=10*1024**3
                for _ in range(3):
                    paths=rotate(root,"CC-MAIN-2026-47",max_partitions=2,
                                 download=download,extract=extract)
            self.assertEqual(calls,[set(),{"part-1.parquet"}])
            self.assertEqual(len(paths),2)
            self.assertEqual(paths[0].read_text(),"https://example.org/watch/1\n")
