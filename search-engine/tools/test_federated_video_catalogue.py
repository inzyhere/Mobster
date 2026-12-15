from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from federated_video_catalogue import discover_catalogue, acknowledge_catalogue, local_urls, DIRECTORY

class FederatedDiscoveryTests(unittest.TestCase):
    def test_persist_until_admitted_and_only_local_public(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"state.json"
            calls=[]
            def request(origin,route):
                calls.append((origin,route))
                if origin==DIRECTORY:
                    return {"total":1,"data":[{"host":"example.org"}]}
                return {"total":3,"data":[
                    {"isLocal":True,"privacy":{"id":1},"url":origin+"/w/abc"},
                    {"isLocal":False,"privacy":{"id":1},"url":origin+"/w/remote"},
                    {"isLocal":True,"privacy":{"id":2},"url":origin+"/w/private"}]}
            urls=discover_catalogue(path,now=100,request=request)
            self.assertEqual(urls,["https://example.org/w/abc"])
            self.assertEqual(discover_catalogue(path,now=5000,request=request),urls)
            self.assertEqual(len(calls),2)
            acknowledge_catalogue(path,set(urls))
            self.assertEqual(discover_catalogue(path,now=5001,request=request),[])
    def test_cross_host_and_invalid_rows(self):
        self.assertEqual(local_urls("example.org",[None,{"isLocal":True,"privacy":{"id":1},"url":"https://other.org/w/a"}]),[])

    def test_known_publishers_progress_during_directory_outage(self):
        import json
        from urllib.parse import parse_qs,urlsplit
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"state.json"
            path.write_text(json.dumps({"directory_offset":20,"publishers":{
                "example.org":{"offset":30,"next_due":0}},"pending":[],"next_due":0}))
            def request(origin,route):
                if origin==DIRECTORY:
                    self.assertTrue(route.startswith("/api/v1/instances/hosts?"))
                    raise OSError("directory unavailable")
                self.assertEqual(parse_qs(urlsplit(route).query)["start"],["30"])
                return {"total":31,"data":[{"isLocal":True,"privacy":{"id":1},
                         "nsfw":False,"url":origin+"/w/public"}]}
            self.assertEqual(discover_catalogue(path,now=100,request=request),
                             ["https://example.org/w/public"])
            state=json.loads(path.read_text())
            self.assertEqual(state["directory_offset"],20)
            self.assertEqual(state["publishers"]["example.org"]["offset"],0)

    def test_mature_catalogue_rows_are_not_added_to_general_discovery(self):
        self.assertEqual(local_urls("example.org",[{"isLocal":True,"privacy":{"id":1},
                         "nsfw":True,"url":"https://example.org/w/a"}]),[])

    def test_full_host_directory_paginates_locally(self):
        from federated_video_catalogue import directory_page
        rows=[f"p{i}.example.org" for i in range(65)]
        page,total,following=directory_page({"hosts":rows},20)
        self.assertEqual(page,rows[20:40])
        self.assertEqual((total,following),(65,40))
        self.assertEqual(directory_page({"total":65,"data":rows},60),(rows[60:],65,0))

    def test_explicit_robots_failure_stage(self):
        from federated_video_catalogue import public_json,CatalogueStageError
        def fetcher(*args,**kwargs):
            return b"<html>not robots</html>"
        with self.assertRaises(CatalogueStageError) as exc:
            public_json(DIRECTORY,"/api/v1/instances/hosts",fetcher=fetcher)
        self.assertEqual(exc.exception.stage,"robots_parse")


    def test_bootstrap_survives_directory_parse_failure(self):
        from contextlib import redirect_stdout
        import io
        import json
        from federated_video_catalogue import CatalogueStageError
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"state.json"
            def request(origin,route):
                if origin==DIRECTORY:
                    raise CatalogueStageError("robots_parse",ValueError("not robots text"))
                self.assertEqual(origin,"https://example.org")
                return {"total":1,"data":[{"isLocal":True,"privacy":{"id":1},
                        "nsfw":False,"url":origin+"/w/abc"}]}
            out=io.StringIO()
            with redirect_stdout(out):
                urls=discover_catalogue(path,now=100,request=request,bootstrap_hosts=("example.org",))
            self.assertEqual(urls,["https://example.org/w/abc"])
            self.assertEqual(json.loads(out.getvalue().splitlines()[0])["failure_reason"],"non_robots_body")
            self.assertEqual(json.loads(path.read_text())["catalogue_completed"],1)


    def test_independent_catalogues_overlap_without_parallel_www_aliases(self):
        import json
        from threading import Barrier
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"state.json"
            hosts=["a.example.org","b.example.org","c.example.org","www.a.example.org"]
            path.write_text(json.dumps({"directory_offset":0,"directory_due":1000,
                "publishers":{host:{"offset":0,"next_due":0} for host in hosts},
                "pending":[],"next_due":0}))
            barrier=Barrier(3,timeout=5)
            def request(origin,route):
                self.assertNotEqual(origin,DIRECTORY)
                self.assertNotEqual(origin,"https://www.a.example.org")
                barrier.wait()
                if origin=="https://a.example.org":
                    raise TimeoutError()
                return {"total":1,"data":[{"isLocal":True,"privacy":{"id":1},
                    "nsfw":False,"url":origin+"/w/public"}]}
            urls=discover_catalogue(path,now=100,request=request)
            self.assertEqual(urls,["https://b.example.org/w/public","https://c.example.org/w/public"])
            state=json.loads(path.read_text())
            self.assertEqual(state["catalogue_attempted"],3)
            self.assertEqual(state["catalogue_completed"],2)
            self.assertEqual(state["publishers"]["a.example.org"]["failures"],1)
            self.assertNotIn("last_selected",state["publishers"]["www.a.example.org"])
