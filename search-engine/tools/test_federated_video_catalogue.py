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
