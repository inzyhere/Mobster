"""Test the new owner-scoped delete at the HTTP entry point."""
import io
import json
import unittest
from unittest.mock import patch
from backend.mobster.http_api import FeedHttpApi
from backend.tests.test_http_api import FakeConnection, FakeRepository

OWNER="11111111-1111-4111-8111-111111111111"
ASSET="22222222-2222-4222-8222-222222222222"

class OwnerDeleteHttpTests(unittest.TestCase):
    def request(self, method, token=None):
        con=FakeConnection()
        app=FeedHttpApi(lambda:con,b"x"*32,lambda value:OWNER if value=="valid" else None,
                        repository_factory=FakeRepository)
        payload=json.dumps({"assetId":ASSET}).encode()
        environ={"REQUEST_METHOD":method,"PATH_INFO":"/me/content/delete","QUERY_STRING":"",
                 "CONTENT_LENGTH":str(len(payload)),"CONTENT_TYPE":"application/json",
                 "wsgi.input":io.BytesIO(payload)}
        if token:
            environ["HTTP_AUTHORIZATION"]="Bearer "+token
        result={}
        def start(status, headers):
            result["status"]=status
            result["headers"]=dict(headers)
        body=json.loads(b"".join(app(environ,start)))
        return result,body,con

    def test_authenticated_deletion_entry_and_commit(self):
        with patch("backend.mobster.report_service.delete_owned_content",
                   return_value={"assetId":ASSET,"deleted":True}) as deletion:
            result,body,con=self.request("POST","valid")
            self.assertEqual(result["status"],"200 OK")
            self.assertEqual(result["headers"]["Cache-Control"],"no-store")
            self.assertEqual(body,{"assetId":ASSET,"deleted":True})
            deletion.assert_called_once_with(con,OWNER,{"assetId":ASSET})
            self.assertEqual(con.commits,1)

    def test_unauthenticated_and_wrong_method_do_not_delete(self):
        with patch("backend.mobster.report_service.delete_owned_content") as deletion:
            self.assertEqual(self.request("POST")[0]["status"],"401 Unauthorized")
            self.assertEqual(self.request("GET","valid")[0]["status"],"405 Method Not Allowed")
            deletion.assert_not_called()

    def test_other_owner_denied_without_commit(self):
        with patch("backend.mobster.report_service.delete_owned_content",side_effect=ValueError("asset unavailable")):
            result,_,con=self.request("POST","valid")
            self.assertEqual(result["status"],"400 Bad Request")
            self.assertEqual(con.commits,0)
            self.assertGreater(con.rollbacks,0)


class OwnerDeleteRateLimitTests(unittest.TestCase):
    def test_owner_delete_reuses_content_management_bucket(self):
        from backend.mobster.rate_limit import DatabaseRateLimitMiddleware
        policy = DatabaseRateLimitMiddleware._policy
        self.assertEqual(policy("/me/content/delete", "POST"), ("content-management", 30, 60))
        self.assertEqual(policy("/me/content/delete", "POST"), policy("/me/posts/withdraw", "POST"))
