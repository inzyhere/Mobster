import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from video_worker import production_dsn, supervise, PRODUCTION_HOST


class WorkerTests(unittest.TestCase):
    def test_private_endpoint_guard(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"dsn"
            path.write_text(f"postgresql://user:password@{PRODUCTION_HOST}/neondb?sslmode=require")
            path.chmod(0o600)
            self.assertIn(PRODUCTION_HOST,production_dsn(path))
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                production_dsn(path)
            path.chmod(0o600)
            path.write_text("postgresql://u:p@other.neon.tech/db?sslmode=require")
            with self.assertRaises(ValueError):
                production_dsn(path)

    def test_restart_resumes_and_failure_is_redacted(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            dsn=root/"dsn"
            dsn.write_text(f"postgresql://user:password@{PRODUCTION_HOST}/neondb?sslmode=require")
            dsn.chmod(0o600)
            args=(root/"binary",root/"data",root/"work",root/"hosts",[],dsn)
            def fail(*args,**kwargs):
                raise RuntimeError("secret")
            first=supervise(*args,once=True,run=fail,clock=lambda:100)
            self.assertEqual(first["status"],"error")
            self.assertNotIn("secret",json.dumps(first))
            second=supervise(*args,once=True,run=lambda *a,**k:{"database_applied":True,"eligible":7},clock=lambda:100)
            self.assertEqual(second["sequence"],2)
            self.assertEqual(second["eligible"],7)
            self.assertEqual(second["failures"],0)


    def test_local_only_supervisor_never_requires_production_dsn(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            def crawl(*args,**kwargs):
                self.assertIsNone(kwargs["dsn"])
                self.assertTrue(kwargs["auto_discover"])
                self.assertTrue(kwargs["federated"])
                self.assertEqual(kwargs["lightweight_cdx"],"latest")
                return {"database_applied":False,"eligible":3}
            result=supervise(root/"binary",root/"data",root/"work",root/"hosts",[],None,
                             once=True,run=crawl,clock=lambda:100,lightweight_cdx="latest")
            self.assertEqual(result["status"],"ok")
            self.assertFalse(result["publication"])
            self.assertEqual(result["eligible"],3)
