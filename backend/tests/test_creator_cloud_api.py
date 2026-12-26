import unittest
from unittest.mock import MagicMock, Mock, patch
from urllib.parse import urlencode

from mobster.creator_cloud_api import CreatorCloudService, verified_single_account, dispatch, OPTIONS
from mobster.creator_cloud_onboarding import CloudConsentError


class CreatorCloudApiTests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"
    SUBJECT = "a" * 32

    def setUp(self):
        self.store = Mock()
        self.store.consume_attempt.return_value = (self.OWNER, "verifier")
        self.exchange = Mock(return_value={"access_token":"access","refresh_token":"refresh","expires_in":600})
        self.verify = Mock(return_value=self.SUBJECT)
        self.service = CreatorCloudService(self.store, client_id="id", client_secret="secret",
            redirect_uri="https://example.com/v1/storage/cloudflare/callback",
            scopes=["account.read","offline_access"], exchange=self.exchange, verify_account=self.verify)

    def test_start_persists_before_return(self):
        result = self.service.start(self.OWNER)
        attempt = self.store.save_attempt.call_args.args[0]
        self.assertEqual(result["authorizationUrl"], attempt.authorization_url)
        self.assertEqual(attempt.owner_account_id, self.OWNER)
        self.assertEqual(result["expiresInSeconds"], 600)

    def test_callback_uses_persisted_owner_and_provider_verified_account(self):
        self.service.callback(urlencode({"state":"state","code":"code"}))
        self.store.consume_attempt.assert_called_once_with("state")
        self.verify.assert_called_once_with("access")
        args = self.store.save_authorization.call_args.args
        self.assertEqual(args[:3], (self.OWNER,"cloudflare_r2",self.SUBJECT))
        self.assertIn("expires_at", args[3])

    def test_replayed_or_expired_attempt_stops_before_exchange(self):
        self.store.consume_attempt.side_effect = CloudConsentError("expired")
        with self.assertRaises(CloudConsentError):
            self.service.callback("state=state&code=code")
        self.exchange.assert_not_called()

    def test_duplicate_state_and_injected_owner_rejected(self):
        for query in ("state=a&state=b&code=c", "state=a&code=b&owner=other"):
            with self.assertRaises(CloudConsentError):
                self.service.callback(query)
        self.store.consume_attempt.assert_not_called()

    def test_denied_consent_consumes_state_without_token_exchange(self):
        with self.assertRaises(CloudConsentError):
            self.service.callback("state=state&error=access_denied")
        self.store.consume_attempt.assert_called_once()
        self.exchange.assert_not_called()

    def test_account_verification_rejects_ambiguous_access(self):
        get = Mock()
        get.return_value.status_code = 200
        get.return_value.json.return_value = {"success":True,
            "result":[{"id":self.SUBJECT}], "result_info":{"total_count":2}}
        with self.assertRaises(CloudConsentError):
            verified_single_account("access", http_get=get)
        get.return_value.json.return_value["result_info"]["total_count"] = 1
        self.assertEqual(verified_single_account("access", http_get=get), self.SUBJECT)
        self.assertFalse(get.call_args.kwargs["allow_redirects"])

    def test_disabled_options_do_not_advertise_connect(self):
        api = Mock()
        api._account_id.return_value = self.OWNER
        with patch.object(CreatorCloudService, "from_environment", return_value=None), patch(
                "mobster.creator_cloud_api.list_local_connections", return_value=[]), patch(
                "mobster.creator_cloud_api.list_local_standard_connections", return_value=[]):
            dispatch(api, {"PATH_INFO":OPTIONS,"REQUEST_METHOD":"GET"}, Mock(), "request")
        payload = api._response.call_args.args[2]
        self.assertTrue(all(not p["connectAvailable"] for p in payload["options"]))
        self.assertEqual(payload["connections"], [])

    def test_disabled_terabox_lists_and_disconnects_without_provider(self):
        cid = "00000000-0000-0000-0000-000000000002"
        connection = {"connectionId": cid, "provider": "terabox", "state": "authorized",
                      "publicUploadAvailable": False}
        api = Mock()
        api._account_id.return_value = self.OWNER
        api._read_json.return_value = {"connectionId": cid}
        with patch.object(CreatorCloudService, "from_environment", return_value=None), patch(
                "mobster.creator_cloud_api.list_local_connections", return_value=[connection]) as listing, patch(
                "mobster.creator_cloud_api.list_local_standard_connections", return_value=[]), patch(
                "mobster.creator_cloud_api.disconnect_local", return_value={"state": "revoked"}) as disconnect:
            dispatch(api, {"PATH_INFO":OPTIONS, "REQUEST_METHOD":"GET"}, Mock(), "request")
            payload = api._response.call_args.args[2]
            self.assertEqual(payload["connections"], [connection])
            option = next(p for p in payload["options"] if p["id"] == "terabox")
            self.assertFalse(option["connectAvailable"])
            self.assertTrue(option["disconnectAvailable"])
            self.assertFalse(option["publicUploadAvailable"])
            listing.assert_called_once_with(api.connection_factory, self.OWNER)
            for action in ("connect", "preflight", "poll"):
                dispatch(api, {"PATH_INFO":"/me/storage/terabox/"+action, "REQUEST_METHOD":"POST"}, Mock(), "request")
                self.assertEqual(api._response.call_args.args[1], "503 Service Unavailable")
            dispatch(api, {"PATH_INFO":"/me/storage/terabox/disconnect", "REQUEST_METHOD":"POST"}, Mock(), "request")
            self.assertEqual(api._response.call_args.args[1], "200 OK")
            disconnect.assert_called_once_with(api.connection_factory, self.OWNER, cid)
            api._account_id.return_value = None
            dispatch(api, {"PATH_INFO":"/me/storage/terabox/disconnect", "REQUEST_METHOD":"POST"}, Mock(), "request")
            self.assertEqual(api._response.call_args.args[1], "401 Unauthorized")
            self.assertEqual(disconnect.call_count, 1)

    def test_local_metadata_listing_and_disconnect_only_touch_owner_credentials(self):
        from mobster.terabox import list_local_connections, disconnect_local
        cid = "00000000-0000-0000-0000-000000000002"
        connect = MagicMock()
        db = connect.return_value.__enter__.return_value
        cur = db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = ("mobster_creator_cloud_connection",)
        cur.fetchall.return_value = [(cid, "authorized")]
        self.assertEqual(list_local_connections(connect, self.OWNER), [
            {"connectionId": cid, "provider": "terabox", "state": "authorized", "publicUploadAvailable": False}])
        sql, args = cur.execute.call_args.args
        self.assertIn("owner_account_id=%s", sql)
        self.assertIn("provider='terabox'", sql)
        self.assertNotIn("sealed_credentials", sql)
        self.assertEqual(args, (self.OWNER,))
        cur.reset_mock()
        cur.rowcount = 1
        with patch("mobster.terabox.requests.request") as request:
            self.assertEqual(disconnect_local(connect, self.OWNER, cid), {"state": "revoked"})
            request.assert_not_called()
        pending, deletion, hide = [call.args for call in cur.execute.call_args_list]
        self.assertIn("DELETE FROM mobster_terabox_device", pending[0])
        self.assertEqual(pending[1], (self.OWNER,))
        self.assertIn("sealed_credentials=NULL", deletion[0])
        self.assertIn("provider='terabox'", deletion[0])
        self.assertEqual(deletion[1], (self.OWNER, cid))
        self.assertIn("availability_state='unavailable'", hide[0])
        self.assertEqual(hide[1], (cid,))
        cur.reset_mock()
        cur.rowcount = 0
        with self.assertRaises(CloudConsentError):
            disconnect_local(connect, self.OWNER, cid)
        self.assertEqual(cur.execute.call_count, 2)  # no publication changes on mismatch

    def test_standard_revocation_does_not_require_vault_or_provider(self):
        cid = "00000000-0000-0000-0000-000000000002"
        api = Mock()
        api._account_id.return_value = self.OWNER
        api._read_json.return_value = {"connectionId": cid}
        connection = {"connectionId": cid, "provider": "backblaze_b2",
                      "state": "authorized", "publicUploadAvailable": False}
        with patch.object(CreatorCloudService, "from_environment", return_value=None), patch(
                "mobster.creator_cloud_api.list_local_connections", return_value=[]), patch(
                "mobster.creator_cloud_api.list_local_standard_connections", return_value=[connection]), patch(
                "mobster.creator_cloud_api.disconnect_standard_local", return_value={"state": "revoked"}) as revoke:
            dispatch(api, {"PATH_INFO": OPTIONS, "REQUEST_METHOD": "GET"}, Mock(), "request")
            payload = api._response.call_args.args[2]
            self.assertEqual(payload["connections"], [connection])
            self.assertTrue(all(p["disconnectAvailable"] for p in payload["options"]))
            self.assertFalse(any(p["connectAvailable"] for p in payload["options"]))
            for route, provider in (("backblaze", "backblaze_b2"), ("cloudflare", "cloudflare_r2")):
                dispatch(api, {"PATH_INFO": "/me/storage/"+route+"/disconnect", "REQUEST_METHOD": "POST"},
                         Mock(), "request")
                revoke.assert_called_with(api.connection_factory, self.OWNER, provider, cid)
                self.assertEqual(api._response.call_args.args[1], "200 OK")
            api._account_id.return_value = None
            dispatch(api, {"PATH_INFO": "/me/storage/backblaze/disconnect", "REQUEST_METHOD": "POST"},
                     Mock(), "request")
            self.assertEqual(api._response.call_args.args[1], "401 Unauthorized")
            self.assertEqual(revoke.call_count, 2)

    def test_standard_disconnect_scopes_owner_provider_and_id(self):
        from mobster.creator_cloud_store import disconnect_standard_local
        cid = "00000000-0000-0000-0000-000000000002"
        connect = MagicMock()
        db = connect.return_value.__enter__.return_value
        cur = db.cursor.return_value.__enter__.return_value
        for provider in ("backblaze_b2", "cloudflare_r2"):
            cur.reset_mock()
            cur.rowcount = 1
            self.assertEqual(disconnect_standard_local(connect, self.OWNER, provider, cid),
                             {"state": "revoked"})
            sql, args = cur.execute.call_args_list[0].args
            self.assertIn("sealed_credentials=NULL", sql)
            self.assertIn("owner_account_id=%s AND provider=%s AND connection_id=%s", sql)
            self.assertEqual(args, (self.OWNER, provider, cid))
            self.assertEqual(cur.execute.call_args_list[-1].args[1], (cid,))
            self.assertEqual(cur.execute.call_count, 3 if provider == "cloudflare_r2" else 2)
            cur.reset_mock()
            cur.rowcount = 0
            with self.assertRaises(CloudConsentError):
                disconnect_standard_local(connect, self.OWNER, provider, cid)
            self.assertEqual(cur.execute.call_count, 1)

    def test_b2_dev_link_is_only_for_authenticated_owner(self):
        api = Mock()
        api._read_json.return_value = {"keyId": "scoped", "applicationKey": "test"}
        with patch.dict("os.environ", {"MOBSTER_CREATOR_B2_DEV_ACCOUNT_ID": self.OWNER}, clear=True), patch.object(
                CreatorCloudService, "from_environment", return_value=None), patch(
                "mobster.creator_cloud_api.CredentialVault.from_environment", return_value=Mock()), patch(
                "mobster.creator_cloud_api.CreatorCloudStore") as store, patch(
                "mobster.creator_cloud_api.list_local_connections", return_value=[]), patch(
                "mobster.creator_cloud_api.list_local_standard_connections", return_value=[]), patch(
                "mobster.creator_cloud_api.connect_backblaze",
                return_value={"state": "spending_control_required", "publicUploadAvailable": False,
                              "effectiveUploadLimitBytes": 0}) as connect:
            store.return_value.list_connections.return_value = []
            api._account_id.return_value = self.OWNER
            dispatch(api, {"PATH_INFO": OPTIONS, "REQUEST_METHOD": "GET"}, Mock(), "request")
            payload = api._response.call_args.args[2]
            option = next(p for p in payload["options"] if p["id"] == "backblaze_b2")
            self.assertTrue(option["connectAvailable"])
            self.assertFalse(option["publicUploadAvailable"])
            dispatch(api, {"PATH_INFO": "/me/storage/backblaze/connect", "REQUEST_METHOD": "POST"}, Mock(), "request")
            self.assertEqual(api._response.call_args.args[1], "200 OK")
            self.assertFalse(api._response.call_args.args[2]["publicUploadAvailable"])
            connect.assert_called_once()
            api._account_id.return_value = "00000000-0000-0000-0000-000000000002"
            dispatch(api, {"PATH_INFO": OPTIONS, "REQUEST_METHOD": "GET"}, Mock(), "request")
            payload = api._response.call_args.args[2]
            option = next(p for p in payload["options"] if p["id"] == "backblaze_b2")
            self.assertFalse(option["connectAvailable"])
            dispatch(api, {"PATH_INFO": "/me/storage/backblaze/connect", "REQUEST_METHOD": "POST"}, Mock(), "request")
            self.assertEqual(api._response.call_args.args[1], "503 Service Unavailable")
            connect.assert_called_once()

    def test_b2_owner_receives_only_safe_specific_error(self):
        from mobster.creator_b2_onboarding import B2ConnectionError
        api = Mock()
        api._account_id.return_value = self.OWNER
        api._read_json.return_value = {"keyId": "example", "applicationKey": "hiddensecret"}
        with patch.dict("os.environ", {"MOBSTER_CREATOR_B2_DEV_ACCOUNT_ID": self.OWNER}, clear=True), patch.object(
                CreatorCloudService, "from_environment", return_value=None), patch(
                "mobster.creator_cloud_api.CredentialVault.from_environment", return_value=Mock()), patch(
                "mobster.creator_cloud_api.CreatorCloudStore"), patch(
                "mobster.creator_cloud_api.connect_backblaze",
                side_effect=B2ConnectionError("b2_prefix_scope", "Set the exact Mobster file name prefix.")):
            dispatch(api, {"PATH_INFO": "/me/storage/backblaze/connect", "REQUEST_METHOD": "POST"}, Mock(), "request")
            self.assertEqual(api._response.call_args.args[1], "400 Bad Request")
            self.assertEqual(api._problem.call_args.args[2], "b2_prefix_scope")
            self.assertNotIn("hiddensecret", repr(api._problem.call_args))

    def test_configuration_requires_public_versioned_callback(self):
        config = {"MOBSTER_CREATOR_CLOUD_CONSENT_ENABLED":"true",
                  "MOBSTER_CF_OAUTH_CLIENT_ID":"id",
                  "MOBSTER_CF_OAUTH_CLIENT_SECRET":"secret",
                  "MOBSTER_CF_OAUTH_SCOPES":"account.read offline_access",
                  "MOBSTER_CF_OAUTH_REDIRECT_URI":"https://example.com/v1/storage/cloudflare/callback"}
        with patch.dict("os.environ",config,clear=True), patch(
                "mobster.creator_cloud_api.CredentialVault.from_environment",return_value=Mock()):
            self.assertIsNotNone(CreatorCloudService.from_environment(Mock()))
            with patch.dict("os.environ",{"MOBSTER_CF_OAUTH_REDIRECT_URI":
                                          "https://example.com/storage/cloudflare/callback"}):
                self.assertIsNone(CreatorCloudService.from_environment(Mock()))
