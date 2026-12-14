import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from video_lifecycle import lifecycle, checked_database_url


class LifecycleTests(unittest.TestCase):
    def test_default_local_repeated_cycle(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            hosts=root/"hosts"
            hosts.write_text("example.org\n")
            calls=[]
            def crawl(*args,**kw):
                calls.append(args[3])
                return {"latest_snapshot":None,"database_applied":False}
            out=lifecycle(root/"binary",root/"data",root/"work",hosts,[],cycles=2,
                          run_cycle=crawl,sleep=lambda _:None,
                          run_publish=lambda *a,**k:self.fail("unexpected write"))
            self.assertEqual(len(calls),2)
            self.assertEqual(out["cycle"],2)
            self.assertFalse(out["database_applied"])

    def test_endpoint_mismatch_and_default_environment(self):
        with patch.dict("os.environ",{"DATABASE_URL":"postgresql://a:b@production.neon.tech/db"},clear=True):
            with self.assertRaises(ValueError): checked_database_url("production.neon.tech")
        with patch.dict("os.environ",{"MOBSTER_REHEARSAL_DATABASE_URL":"postgresql://a:b@rehearsal.neon.tech/db"},clear=True):
            with self.assertRaises(ValueError): checked_database_url("production.neon.tech")
            self.assertTrue(checked_database_url("rehearsal.neon.tech").endswith("/db"))
