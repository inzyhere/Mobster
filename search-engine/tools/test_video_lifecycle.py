from contextlib import closing
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from video_lifecycle import lifecycle, checked_database_url, expand_scope, update_discovery_schedule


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

    def test_automatic_scope_is_persisted_and_bounded(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            extra=[f"https://p{i}.org/watch/{j}" for i in range(40) for j in range(2)]
            first,batch,added=expand_scope(root,root,["base.org"],extra)
            self.assertEqual(len(added),12)
            self.assertEqual(len(first),13)
            second,batch,added=expand_scope(root,root,["base.org"],extra)
            self.assertTrue(set(first)<=set(second))
            self.assertEqual(len(second),25)
            self.assertLessEqual(len(batch),32)

    def test_archive_bootstrap_feeds_live_discovery_not_database(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            host=root/"hosts"
            host.write_text("base.org\n")
            source=root/"local.parquet"
            source.touch()
            url="https://new.org/watch/single"
            def archive(paths,work,binary,**kw):
                self.assertEqual(paths,[source])
                return [url]
            def crawl(binary,data,work,hosts,extra,**kw):
                self.assertIn("new.org",hosts)
                self.assertIn(url,extra)
                self.assertEqual(kw["archive_candidates"],[url])
                return {"latest_snapshot":None,"database_applied":False}
            out=lifecycle(root/"binary",root/"data",root/"work",host,[],
                          auto_discover=True,archive_parquet=[source],
                          run_archive=archive,run_cycle=crawl)
            self.assertFalse(out["database_applied"])

    def test_endpoint_mismatch_and_default_environment(self):
        with patch.dict("os.environ",{"DATABASE_URL":"postgresql://a:b@production.neon.tech/db"},clear=True):
            with self.assertRaises(ValueError): checked_database_url("production.neon.tech")
        with patch.dict("os.environ",{"MOBSTER_REHEARSAL_DATABASE_URL":"postgresql://a:b@rehearsal.neon.tech/db"},clear=True):
            with self.assertRaises(ValueError): checked_database_url("production.neon.tech")
            self.assertTrue(checked_database_url("rehearsal.neon.tech").endswith("/db"))

    def test_registry_grows_past_legacy_cap_and_rotates_old_hosts(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            legacy=[f"p{i}.org" for i in range(256)]
            (root/"automatic-crawl-hosts.txt").write_text("\n".join(legacy)+"\n")
            new="https://new.org/watch/a"
            hosts,batch,added=expand_scope(root,root,[legacy[0]],[],[new])
            self.assertEqual(len(hosts),257)
            self.assertIn("new.org",added)
            self.assertIn("new.org",batch)
            visited=set(batch)
            for _ in range(10):
                hosts,batch,_=expand_scope(root,root,[legacy[0]],[],[new])
                self.assertLessEqual(len(batch),32)
                visited.update(batch)
            self.assertEqual(set(hosts),visited)
            self.assertEqual(len(hosts),257)

    def test_due_cooldowns_and_fair_discovery_lane(self):
        import sqlite3
        import json
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            hosts=[f"p{i}.org" for i in range(60)]
            (root/"automatic-crawl-hosts.txt").write_text("\n".join(hosts)+"\n")
            expand_scope(root,root,[hosts[0]],[],now=100)
            state_dir=root/"publisher-state"
            state_dir.mkdir()
            (state_dir/(hosts[0]+".json")).write_text(json.dumps({
                "origin":"https://"+hosts[0],"urls":[],"next_run":1000,"yield_score":100}))
            update_discovery_schedule(root,[hosts[0]])
            with closing(sqlite3.connect(root/"publisher-registry.sqlite")) as db, db:
                db.execute("UPDATE publisher SET yield_score=100 WHERE id>40")
            _,batch,_=expand_scope(root,root,[hosts[0]],[],now=200)
            self.assertNotIn(hosts[0],batch)
            self.assertTrue(set(hosts[40:])&set(batch))
            self.assertTrue(set(hosts[1:40])&set(batch))
            self.assertEqual(len(batch),32)


    def test_optional_cdx_directory_failure_keeps_federated_crawl_running(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            hosts=root/"hosts"
            hosts.write_text("base.org\n")
            url="https://peer.tube/videos/watch/abc"
            def catalogue(path):
                return [url]
            def crawl(binary,data,work,approved,extra,**options):
                self.assertIn(url,extra)
                self.assertIn("peer.tube",approved)
                self.assertEqual(options["catalogue_candidates"],[url])
                self.assertNotIn("cdx_work",options)
                return {"latest_snapshot":None,"database_applied":False}
            with patch("video_lifecycle.latest_collection",side_effect=TimeoutError()):
                out=lifecycle(root/"binary",root/"data",root/"work",hosts,[],
                              auto_discover=True,federated=True,lightweight_cdx="latest",
                              run_catalogue=catalogue,run_topics=lambda *a,**k:[],run_cycle=crawl)
            self.assertEqual(out["cdx_collection_status"],"unavailable")
            self.assertFalse(out["database_applied"])


    def test_failed_publication_recovers_existing_export_without_crawl(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            hosts=root/"hosts"
            hosts.write_text("example.org\n")
            work=root/"work"
            snapshot=work/"exports"/"snapshot-1"
            snapshot.mkdir(parents=True)
            dsn="postgresql://user:secret@rehearsal.neon.tech/db"
            args=(root/"binary",root/"data",work,hosts,[])
            def crawl(*args,**kwargs):
                return {"latest_snapshot":str(snapshot)}
            def failed_publish(*args,**kwargs):
                raise OSError("temporarily unavailable")
            with self.assertRaises(RuntimeError):
                lifecycle(*args,dsn=dsn,run_cycle=crawl,run_publish=failed_publish)
            checkpoint=work/"pending-publication.json"
            self.assertTrue(checkpoint.exists())
            self.assertNotIn("secret",checkpoint.read_text())
            def publish(path,scope,connection,**kwargs):
                self.assertEqual(path,snapshot)
                self.assertEqual(scope,{"example.org"})
                self.assertEqual(connection,dsn)
                return {"eligible":3,"database_applied":True,"embeddings_written":0}
            result=lifecycle(*args,dsn=dsn,
                             run_cycle=lambda *a,**k:self.fail("unexpected recrawl"),
                             run_publish=publish)
            self.assertTrue(result["publication_recovered"])
            self.assertEqual(result["eligible"],3)
            self.assertFalse(checkpoint.exists())

    def test_pending_export_cannot_be_retargeted_or_published_in_local_mode(self):
        from video_lifecycle import save_pending_publication
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            hosts=root/"hosts"
            hosts.write_text("example.org\n")
            work=root/"work"
            snapshot=work/"exports"/"snapshot-1"
            snapshot.mkdir(parents=True)
            save_pending_publication(work,"postgresql://u:p@rehearsal.neon.tech/db",snapshot)
            args=(root/"binary",root/"data",work,hosts,[])
            def no_publish(*a,**k):
                self.fail("unexpected publication")
            with self.assertRaises(RuntimeError):
                lifecycle(*args,dsn="postgresql://u:p@other.neon.tech/db",
                          run_cycle=lambda *a,**k:self.fail("unexpected crawl"),
                          run_publish=no_publish)
            result=lifecycle(*args,run_cycle=lambda *a,**k:{"latest_snapshot":None},
                             run_publish=no_publish)
            self.assertFalse(result["database_applied"])
            self.assertTrue((work/"pending-publication.json").exists())
