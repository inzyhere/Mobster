import json
import unittest
from unittest.mock import MagicMock
from backend.mobster.search_gateway import SearchGateway
from backend.mobster.global_web_search import QUOTA_KEY

class GlobalSearchTests(unittest.TestCase):
    def test_global_metadata_and_server_only_key(self):
        gateway=SearchGateway(MagicMock(),enabled=True,global_key="test-key")
        gateway.opener=MagicMock()
        response=gateway.opener.open.return_value.__enter__.return_value
        response.headers.get_content_type.return_value="application/json"
        response.read.return_value=json.dumps({"results":[{"url":"https://example.org/a","title":"Test","content":"Snippet","raw_content":"discard"}]}).encode()
        start=MagicMock()
        result=gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET","QUERY_STRING":"q=hello&kind=web",
            QUOTA_KEY:lambda:(True,0)},start)
        self.assertEqual(start.call_args.args[0],"200 OK")
        self.assertEqual(json.loads(result[0])["results"][0]["source_label"],"Tavily Web")
        self.assertNotIn(b"test-key",result[0])
        self.assertNotIn(b"raw_content",result[0])
        req=gateway.opener.open.call_args.args[0]
        self.assertEqual(req.full_url,"https://api.tavily.com/search")
        self.assertEqual(json.loads(req.data)["search_depth"],"basic")

    def test_quota_denial_no_upstream(self):
        gateway=SearchGateway(MagicMock(),enabled=True,global_key="test-key")
        gateway.opener=MagicMock()
        start=MagicMock()
        gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET","QUERY_STRING":"q=hello",
            QUOTA_KEY:lambda:(False,60)},start)
        self.assertEqual(start.call_args.args[0],"429 Too Many Requests")
        gateway.opener.open.assert_not_called()

    def test_suggestions_do_not_use_global_credits(self):
        gateway=SearchGateway(MagicMock(),enabled=True,global_key="test-key")
        gateway.opener=MagicMock()
        gateway.opener.open.return_value.__enter__.return_value.read.return_value=b'{"query":"hello","page":0,"has_more":false,"results":[]}'
        start=MagicMock()
        gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET","QUERY_STRING":"q=hello&kind=suggest",
            QUOTA_KEY:lambda:self.fail("must not reserve")},start)
        self.assertTrue(gateway.opener.open.call_args.args[0].full_url.startswith("http://127.0.0.1:8787/"))
