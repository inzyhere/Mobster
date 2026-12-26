import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, Mock, patch

from mobster.creator_multipart_api import dispatch, matches
from mobster.creator_multipart_service import CreatorMultipartService, MultipartUnavailable


class CreatorMultipartApiTests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"
    UPLOAD = "00000000-0000-0000-0000-000000000002"
    CONNECTION = "00000000-0000-0000-0000-000000000003"
    ROOT = "/me/storage/uploads"

    def setUp(self):
        self.api = Mock()
        self.api._account_id.return_value = self.OWNER
        self.api.creator_multipart_service = None
        self.api._read_json.return_value = {}
        self.api._problem.side_effect = lambda rid, status, code, title: {"code":code}
        self.api._response.side_effect = lambda start, status, body: (status,body)

    def request(self, method, path, body=None):
        self.api._read_json.return_value = {} if body is None else body
        return dispatch(self.api,{"REQUEST_METHOD":method,"PATH_INFO":path},Mock(),"request")

    def test_new_upload_over_one_gib_never_calls_provider(self):
        db = MagicMock()
        db.__enter__.return_value = db
        db.cursor.return_value.__enter__.return_value.fetchone.return_value = None
        store, verifier, resolver = Mock(), Mock(), Mock()
        service = CreatorMultipartService(lambda: db, store, verifier, resolver=resolver)
        with patch.dict("os.environ", {"MOBSTER_IMMEDIATE_PROCESSING_LIMIT_BYTES": str(5*1024**3)}):
            with self.assertRaisesRegex(MultipartUnavailable, "upload limit"):
                service.create(self.OWNER, {"uploadId": self.UPLOAD, "connectionId": self.CONNECTION,
                    "sizeBytes": 1024**3+1, "mimeType": "video/mp4"})
        store.read_authorization.assert_not_called()
        verifier.assert_not_called()
        resolver.assert_not_called()

    def test_disabled_routes_never_issue_grants(self):
        for method, path in (("POST",self.ROOT),("GET",self.ROOT+"/"+self.UPLOAD),
                             ("POST",self.ROOT+"/"+self.UPLOAD+"/part")):
            self.assertTrue(matches(path))
            status,_ = self.request(method,path)
            self.assertEqual(status,"503 Service Unavailable")
        self.api._read_json.assert_not_called()

    def test_owner_comes_from_bearer_not_client(self):
        service = Mock()
        self.api.creator_multipart_service = service
        self.request("POST",self.ROOT+"/"+self.UPLOAD+"/part",{"partNumber":2})
        service.part.assert_called_once_with(self.OWNER,self.UPLOAD,2)
        status,_ = self.request("POST",self.ROOT+"/"+self.UPLOAD+"/part",
                                {"partNumber":2,"owner":"other"})
        self.assertEqual(status,"400 Bad Request")
        service.part.assert_called_once()

    def test_authentication_and_method_checks(self):
        self.api.creator_multipart_service = Mock()
        self.api._account_id.return_value = None
        self.assertEqual(self.request("POST",self.ROOT)[0],"401 Unauthorized")
        self.assertEqual(self.request("GET",self.ROOT)[0],"405 Method Not Allowed")
        self.api.creator_multipart_service.create.assert_not_called()

    def test_completion_and_abort_use_recorded_session(self):
        service = Mock()
        self.api.creator_multipart_service = service
        self.request("POST",self.ROOT+"/"+self.UPLOAD+"/complete")
        service.finish.assert_called_with(self.OWNER,self.UPLOAD,abort=False)
        self.request("POST",self.ROOT+"/"+self.UPLOAD+"/abort")
        service.finish.assert_called_with(self.OWNER,self.UPLOAD,abort=True)

    def test_ambiguous_intent_replay_never_starts_remote_upload(self):
        db = MagicMock()
        db.__enter__.return_value = db
        cur = db.cursor.return_value.__enter__.return_value
        cur.fetchone.side_effect = [(self.OWNER,self.CONNECTION,100,"video/mp4"),
                                   ("recovery_required",100,datetime(2026,12,14,tzinfo=timezone.utc))]
        store, verifier, resolver = Mock(),Mock(),Mock()
        service = CreatorMultipartService(lambda:db,store,verifier,resolver=resolver)
        result = service.create(self.OWNER,{"uploadId":self.UPLOAD,"connectionId":self.CONNECTION,
                                          "sizeBytes":100,"mimeType":"video/mp4"})
        self.assertEqual(result["state"],"recovery_required")
        self.assertEqual(result["publicationState"],"not_published")
        store.read_authorization.assert_not_called()
        verifier.assert_not_called()
        resolver.assert_not_called()
