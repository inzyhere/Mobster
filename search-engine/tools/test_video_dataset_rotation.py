import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from video_dataset_rotation import rotate, cached_seed_files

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


    def test_cached_seed_files_uses_only_committed_partitions(self):
        with TemporaryDirectory() as tmp:
            work=Path(tmp)
            directory=work/"datasets"/"CC-MAIN-2026-47"
            first=directory/"partition-000"
            first.mkdir(parents=True)
            seeds=first/"seeds.txt"
            seeds.write_text("https://example.org/watch/1\n")
            incomplete=directory/"partition-001"
            incomplete.mkdir()
            (incomplete/"seeds.txt").write_text("https://other.org/watch/2\n")
            checkpoint=directory/"rotation.json"
            self.assertEqual(cached_seed_files(work),[])
            checkpoint.write_text(json.dumps({"crawl":directory.name,"completed":[
                {"source":"part-1.parquet","directory":first.name,"candidates":1}]}))
            self.assertEqual(cached_seed_files(work),[seeds.resolve()])
            other=work/"datasets"/"CC-MAIN-2026-46"
            other_seed=other/"partition-000"/"seeds.txt"
            other_seed.parent.mkdir(parents=True)
            other_seed.write_text("https://older.org/watch/1\n")
            (other/"rotation.json").write_text(json.dumps({"crawl":other.name,
                "completed":[{"source":"old.parquet","directory":"partition-000","candidates":1}]}))
            self.assertEqual(cached_seed_files(work),[other_seed.resolve(),seeds.resolve()])

    def test_cached_seed_files_rejects_unsafe_or_missing_checkpoint_entries(self):
        with TemporaryDirectory() as tmp:
            work=Path(tmp)
            directory=work/"datasets"/"CC-MAIN-2026-47"
            directory.mkdir(parents=True)
            checkpoint=directory/"rotation.json"
            for name in ("../outside","partition-001","partition-000"):
                checkpoint.write_text(json.dumps({"crawl":directory.name,"completed":[
                    {"source":"part.parquet","directory":name,"candidates":1}]}))
                with self.assertRaises(ValueError):
                    cached_seed_files(work)
            partition=directory/"partition-000"
            partition.mkdir()
            external=work/"external.txt"
            external.write_text("https://example.org/watch/1\n")
            (partition/"seeds.txt").symlink_to(external)
            with self.assertRaises(ValueError):
                cached_seed_files(work)
