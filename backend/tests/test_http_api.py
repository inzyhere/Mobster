import io
import json
import unittest

from backend.mobster.http_api import FeedHttpApi


class FakeConnection:
    def __init__(self):
        self.closed = False
        self.commits = 0
        self.rollbacks = 0

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class FakeRepository:
    def __init__(self, connection, secret):
        self.connection = connection
        self.secret = secret

    def get_ranked_feed(self, **kwargs):
        return {
            "items": [],
            "nextCursor": None,
            "feedSessionToken": kwargs.get("feed_session_token") or "new-session-token",
        }

    def list_public_topics(self, *, limit=100):
        return {"items": [{"topicId": "11111111-1111-4111-8111-111111111111",
                           "label": "Gaming", "canonicalKeyword": "gaming"}][:limit]}

    def ingest_events(self, token, events, *, expected_account_id):
        return {"accepted": len(events), "received": len(events), "accountId": expected_account_id}

    def get_feedback_state(self, token, content_ids, *, expected_account_id):
        return {"items": [{"contentId": content_id, "liked": True, "disliked": False,
                           "saved": False, "notInterested": False}
                          for content_id in content_ids]}

    def create_social_post(self, account_id, **kwargs):
        return {
            "postId": "22222222-2222-4222-8222-222222222222",
            "creatorId": account_id,
            "authorId": account_id,
            "postType": kwargs["post_type"],
            "body": kwargs["body"],
            "attachmentContentId": kwargs["attachment_content_id"],
            "visibility": kwargs["visibility"],
            "publicationState": "published",
            "rightsState": "pending" if kwargs["post_type"] == "text" else "cleared",
            "moderationState": "pending",
            "createdAt": "2026-12-03T00:00:00+00:00",
            "updatedAt": "2026-12-03T00:00:00+00:00",
        }

    def submit_social_post_rights_declaration(self, account_id, post_id, **kwargs):
        return {
            "declarationId": "44444444-4444-4444-8444-444444444444",
            "postId": post_id,
            "declarationVersion": 1,
            "rightsBasis": kwargs["rights_basis"],
            "rightsDetail": kwargs["rights_detail"],
            "statementVersion": kwargs["statement_version"],
            "reviewState": "pending",
            "submittedAt": "2026-12-03T00:00:00+00:00",
        }

    def review_social_post_rights_declaration(self, account_id, declaration_id, **kwargs):
        return {
            "declarationId": declaration_id,
            "postId": "22222222-2222-4222-8222-222222222222",
            "reviewState": kwargs["decision"],
            "rightsState": "cleared" if kwargs["decision"] == "accepted" else "restricted",
            "reviewerAccountId": account_id,
            "reviewedAt": "2026-12-03T00:00:00+00:00",
        }

    def list_pending_social_post_rights_declarations(self, account_id, *, limit=25):
        return {"items": [{"declarationId": "55555555-5555-4555-8555-555555555555"}],
                "limit": limit}

    def list_pending_social_post_moderation(self, account_id, *, limit=25):
        return {"items": [{"postId": "22222222-2222-4222-8222-222222222222"}]}

    def review_social_post_moderation(self, account_id, post_id, **kwargs):
        return {
            "reviewId": "66666666-6666-4666-8666-666666666666",
            "postId": post_id,
            "moderationState": kwargs["decision"],
            "publicationState": "withdrawn" if kwargs["decision"] == "removed" else "published",
            "reviewerAccountId": account_id,
            "reviewedAt": "2026-12-03T00:00:00+00:00",
        }

    def submit_asset_rights_declaration(self, account_id, content_id, **kwargs):
        return {"declarationId": "44444444-4444-4444-8444-444444444444",
                "contentId": content_id, "reviewState": "pending"}

    def list_pending_asset_rights_declarations(self, account_id, *, limit=25):
        return {"items": [], "limit": limit}

    def review_asset_rights_declaration(self, account_id, declaration_id, **kwargs):
        return {"declarationId": declaration_id, "reviewState": kwargs["decision"]}

    def list_pending_asset_moderation(self, account_id, *, limit=25):
        return {"items": [], "limit": limit}

    def review_asset_moderation(self, account_id, content_id, **kwargs):
        return {"contentId": content_id, "moderationState": kwargs["decision"]}

    def publish_catalogue_asset(self, account_id, content_id, **kwargs):
        return {"contentId": content_id, "publicationState": "published", "replayed": False}
 
    def get_catalogue_asset_status(self, account_id, content_id):
        return {"contentId": content_id, "publicationState": "draft",
                "rightsState": "pending", "moderationState": "pending",
                "safetyState": "clean", "availabilityState": "available",
                "publishable": False}


class MediaFeedRepository(FakeRepository):
    def get_ranked_feed(self, **kwargs):
        return {
            "items": [{
                "contentId": "22222222-2222-4222-8222-222222222222",
                "attachmentContentId": "33333333-3333-4333-8333-333333333333",
                "mediaType": "image", "mediaUrl": None, "thumbnailUrl": None,
            }],
            "nextCursor": None,
            "feedSessionToken": "new-session-token",
        }


class FakeMediaDelivery:
    def __init__(self, url):
        self.url = url
        self.calls = []

    def resolve_published_asset(self, connection, content_id, *, purpose, expires_in_seconds,
                                feed_item=None, account_id=None):
        self.calls.append((content_id, purpose, expires_in_seconds, feed_item, account_id))
        return self.url


class FakeInlineMediaDelivery(FakeMediaDelivery):
    def __init__(self, urls):
        super().__init__(None)
        self.urls = urls
        self.inline_calls = []

    def resolve_feed_asset_urls(self, connection, content_id, *, purposes,
                                expires_in_seconds, feed_item=None, account_id=None):
        self.inline_calls.append((content_id, purposes, expires_in_seconds, account_id))
        if isinstance(self.urls, Exception):
            raise self.urls
        return self.urls


class FakeRecoveryService:
    def __init__(self):
        self.delivered = []
        self.consumed = []

    def prepare_verification(self, connection, account_id, access_token, email):
        if access_token != "valid":
            raise PermissionError("recent authentication is required")
        return {"email": email, "verificationUrl": "https://example.invalid/verify?token=opaque"}

    def deliver_verification(self, prepared):
        self.delivered.append(prepared)

    def consume_verification(self, connection, token):
        self.consumed.append(token)
        if token != "one-time-token":
            from backend.mobster.recovery_service import InvalidRecoveryToken
            raise InvalidRecoveryToken("invalid or expired recovery link")
        return {"verified": True}


class FakeAuthService:
    def create_password_account(self, connection, username, password, device_label=None):
        return {"accountId": "11111111-1111-4111-8111-111111111111",
                "accessToken": "a" * 64, "refreshToken": "r" * 64}

    def create_passkey_account(self, connection, username, device_label=None):
        return {"accountId": "11111111-1111-4111-8111-111111111111",
                "accessToken": "p" * 64, "refreshToken": "q" * 64}

    def create_username_session(self, connection, username, password, device_label=None):
        if password != "correct horse battery staple":
            from backend.mobster.auth_service import InvalidCredentials
            raise InvalidCredentials("invalid username or password")
        return {"accountId": "11111111-1111-4111-8111-111111111111",
                "accessToken": "b" * 64, "refreshToken": "s" * 64}

    def rotate_refresh_token(self, connection, refresh_token):
        return {"accountId": "11111111-1111-4111-8111-111111111111",
                "accessToken": "c" * 64, "refreshToken": "t" * 64}

    def revoke_session(self, connection, access_token):
        return access_token == "valid"


class FakePasskeyService:
    def begin_signup(self, connection, legacy_account=None):
        return {"challengeId": "signup", "publicKey": {"challenge": "test"}}

    def begin_registration(self, connection, account_id, access_token):
        return {"challengeId": "challenge-registration", "publicKey": {"challenge": "abc"}}

    def complete_registration(self, connection, account_id, access_token, challenge_id, credential, display_name=None):
        if challenge_id != "challenge-registration":
            from backend.mobster.passkey_service import InvalidPasskey
            raise InvalidPasskey("invalid passkey ceremony")
        return {"registered": True}

    def list_credentials(self, connection, account_id):
        return {"passwordEnabled": True, "passkeys": [{
            "credentialId": "Y3JlZA", "displayName": "Phone",
            "transports": ["internal"], "createdAt": "2026-01-01T00:00:00+00:00",
            "lastUsedAt": None,
        }]}

    def revoke_credential(self, connection, account_id, access_token, credential_id):
        if credential_id == "last":
            from backend.mobster.passkey_service import PasskeyConflict
            raise PasskeyConflict("add another sign-in method before removing the last passkey")
        if access_token != "valid" or credential_id != "Y3JlZA":
            from backend.mobster.passkey_service import InvalidPasskey
            raise InvalidPasskey("passkey not found")
        return {"revoked": True}

    def begin_authentication(self, connection, username):
        return {"challengeId": "challenge-auth", "publicKey": {"challenge": "def"}}

    def complete_authentication(self, connection, challenge_id, credential, device_label=None):
        return {"accountId": "11111111-1111-4111-8111-111111111111",
                "accessToken": "z" * 64, "refreshToken": "w" * 64}


class FeedHttpApiTests(unittest.TestCase):
    def setUp(self):
        self.connections = []
        def connect():
            item = FakeConnection()
            self.connections.append(item)
            return item
        self.app = FeedHttpApi(
            connect,
            b"x" * 32,
            lambda token: "11111111-1111-4111-8111-111111111111" if token == "valid" else None,
            repository_factory=FakeRepository,
        )

    def request(self, path="/feed", method="GET", query="", headers=None, payload=None):
        headers = headers or {}
        body = json.dumps(payload).encode() if payload is not None else b""
        environ = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "CONTENT_LENGTH": str(len(body)),
            "CONTENT_TYPE": "application/json" if payload is not None else "",
            "wsgi.input": io.BytesIO(body),
        }
        for key, value in headers.items():
            environ["HTTP_" + key.upper().replace("-", "_")] = value
        captured = {}
        def start_response(status, response_headers):
            captured["status"] = status
            captured["headers"] = dict(response_headers)
        raw = b"".join(self.app(environ, start_response))
        return captured, json.loads(raw.decode()) if raw else None

    def test_unexpected_profile_failure_redacts_diagnostic_and_cleans_up(self):
        from unittest.mock import patch
        target = "22222222-2222-4222-8222-222222222222"
        with patch("backend.mobster.relationship_service.public_profile",
                   side_effect=RuntimeError("synthetic secret db credential")):
            with self.assertLogs("backend.mobster.http_api", level="ERROR") as captured:
                response, body = self.request("/community/profiles/" + target,
                    headers={"Authorization": "Bearer valid"})
        self.assertEqual(response["status"], "503 Service Unavailable")
        self.assertEqual(body["code"], "feed_unavailable")
        self.assertTrue(body["retryable"])
        self.assertNotIn("detail", body)
        self.assertTrue(self.connections[-1].closed)
        self.assertGreaterEqual(self.connections[-1].rollbacks, 1)
        event = captured.records[0]
        self.assertIsNone(event.exc_info)
        message = event.getMessage()
        self.assertNotIn("synthetic secret", message)
        self.assertNotIn(target, message)
        diagnostic = json.loads(message.split(" ", 1)[1])
        self.assertEqual(diagnostic["request_id"], body["requestId"])
        self.assertEqual(diagnostic["route"], "/community/profiles/:id")

    def test_profile_header_projection_etag_is_account_scoped_and_returns_empty_304(self):
        from unittest.mock import patch
        account = "11111111-1111-4111-8111-111111111111"
        payload = {"accountId": account, "displayName": "Creator", "username": "creator", "bio": "",
                   "avatarAssetId": None, "publishedCount": 2, "followerCount": 1, "followingCount": 0}
        path = "/me/profile"
        with patch("backend.mobster.creator_profile_service.get_account_profile", return_value=payload) as profile:
            response, body = self.request(path, query="view=header", headers={"Authorization": "Bearer valid"})
            self.assertEqual(response["status"], "200 OK")
            self.assertEqual(body, payload)
            self.assertEqual(response["headers"]["Cache-Control"], "private, no-store")
            tag = response["headers"]["ETag"]
            self.assertRegex(tag, r'^"[0-9a-f]{64}"$')
            profile.assert_called_with(self.connections[-1], account, header_only=True)
            response, body = self.request(path, query="view=header", headers={"Authorization": "Bearer valid", "If-None-Match": tag})
            self.assertEqual(response["status"], "304 Not Modified")
            self.assertIsNone(body)
            self.assertEqual(response["headers"]["ETag"], tag)
            response, body = self.request(path, query="view=header", headers={"If-None-Match": tag})
            self.assertEqual(response["status"], "401 Unauthorized")
            payload["followerCount"] = 2
            response, body = self.request(path, query="view=header", headers={"Authorization": "Bearer valid", "If-None-Match": tag})
            self.assertEqual(response["status"], "200 OK")
            self.assertEqual(body["followerCount"], 2)
            self.assertNotEqual(response["headers"]["ETag"], tag)
            # Existing clients do not opt into a header-only representation.
            response, _ = self.request(path, headers={"Authorization": "Bearer valid"})
            self.assertEqual(response["status"], "200 OK")
            profile.assert_called_with(self.connections[-1], account)
            self.assertNotIn("ETag", response["headers"])

    def test_conditional_metadata_does_not_reuse_validator_between_accounts(self):
        captured = {}
        def start_response(status, headers):
            captured["status"], captured["headers"] = status, dict(headers)
        payload = {"displayName": "same"}
        FeedHttpApi._conditional_metadata_response(start_response, {}, "owner-a", "header", payload)
        tag = captured["headers"]["ETag"]
        body = FeedHttpApi._conditional_metadata_response(start_response, {"HTTP_IF_NONE_MATCH": tag}, "owner-b", "header", payload)
        self.assertEqual(captured["status"], "200 OK")
        self.assertNotEqual(captured["headers"]["ETag"], tag)
        self.assertTrue(body)

    def test_social_receipts_are_explicitly_disabled_and_legacy_writes_remain(self):
        import os
        from unittest.mock import patch
        payload={"targetId":"22222222-2222-4222-8222-222222222222","following":True}
        headers={"Authorization":"Bearer valid","Idempotency-Key":"12345678-1234-4234-9234-123456789abc"}
        result=dict(payload)
        with patch.dict(os.environ,{"MOBSTER_LIBRARY_OUTBOX_ENABLED":"true","MOBSTER_SOCIAL_OUTBOX_ENABLED":"false"}), \
             patch("backend.mobster.relationship_service.set_follow",return_value=result) as handler:
            response,body=self.request("/me/follow",method="POST",headers=headers,payload=payload)
            self.assertEqual(response["status"],"503 Service Unavailable")
            self.assertEqual(body["code"],"social_outbox_disabled")
            handler.assert_not_called()
            response,body=self.request("/me/follow",method="POST",headers={"Authorization":"Bearer valid"},payload=payload)
            self.assertEqual(response["status"],"200 OK")
            self.assertEqual(body,result)
        with patch.dict(os.environ,{"MOBSTER_LIBRARY_OUTBOX_ENABLED":"true","MOBSTER_SOCIAL_OUTBOX_ENABLED":"true"}), \
             patch("backend.mobster.social_mutation_receipts.change_once",return_value=(result,True)) as receipt:
            response,body=self.request("/me/follow",method="POST",headers=headers,payload=payload)
            self.assertEqual(response["status"],"200 OK")
            self.assertEqual(body,result)
            receipt.assert_called_once()

    def test_native_push_status_is_auth_scoped_readonly_and_reports_server_flags(self):
        import os
        from unittest.mock import patch
        path = "/me/notifications/devices"
        headers = {"Authorization": "Bearer valid"}
        self.assertEqual(self.request(path)[0]["status"], "401 Unauthorized")
        self.assertEqual(self.request(path, headers=headers, query="accountId=other")[0]["status"], "400 Bad Request")
        with patch("backend.mobster.push_devices.registration_status", return_value={"registered": False}) as status, \
             patch.dict(os.environ, {"MOBSTER_NATIVE_PUSH_REGISTRATION_ENABLED": "true", "MOBSTER_NATIVE_PUSH_DELIVERY_ENABLED": "true"}):
            result, body = self.request(path, headers=headers)
            self.assertEqual(result["status"], "200 OK")
            self.assertEqual(result["headers"]["Cache-Control"], "no-store")
            self.assertEqual(body, {"registered": False, "registrationEnabled": True, "deliveryEnabled": True})
            status.assert_called_once_with(self.connections[-1], "11111111-1111-4111-8111-111111111111", "valid")
        with patch("backend.mobster.push_devices.register", return_value={"registered": True, "bindingId": "binding"}) as register, \
             patch.dict(os.environ, {"MOBSTER_NATIVE_PUSH_REGISTRATION_ENABLED": "true"}):
            request = {"action": "register", "token": "opaque-sample"}
            result, body = self.request(path, "POST", headers=headers, payload=request)
            self.assertEqual(result["status"], "200 OK")
            self.assertTrue(body["registered"])
            register.assert_called_once_with(self.connections[-1], "11111111-1111-4111-8111-111111111111", "valid", request)

    def test_beta_profile_avatar_upload_routes_accept_only_private_bounded_jpeg(self):
        from unittest.mock import Mock, patch
        self.app.upload_storage = Mock()
        headers = {"Authorization": "Bearer valid", "Idempotency-Key": "avatar-upload-0001"}
        upload = "22222222-2222-4222-8222-222222222222"
        payload = {"displayName": "Profile photo", "declaredMimeType": "image/jpeg",
                   "sizeBytes": 2048, "visibility": "private", "publishImmediately": True,
                   "profileAvatar": True}
        with patch("backend.mobster.http_api.PostgresUploadCoordinator.create_session",
                   return_value={"state": "created", "uploadId": upload}) as create:
            response, _ = self.request("/uploads", "POST", headers=headers, payload=payload)
            self.assertEqual(response["status"], "201 Created")
            self.assertEqual(create.call_args.kwargs["visibility"], "private")
            for bad in ({"visibility": "public"}, {"declaredMimeType": "image/png"},
                        {"sizeBytes": 46081}, {"publishImmediately": False}, {"profileAvatar": False}):
                response, _ = self.request("/uploads", "POST", headers=headers, payload=dict(payload, **bad))
                self.assertEqual(response["status"], "400 Bad Request")
            self.assertEqual(create.call_count, 1)
        payload = {"sha256": "a" * 64, "publishImmediately": True, "attested": True, "profileAvatar": True}
        with patch("backend.mobster.http_api.PostgresUploadCoordinator.finalize",
                   return_value={"state": "verified", "publicationState": "published", "visibility": "private"}) as finalize:
            response, body = self.request("/uploads/" + upload + "/finalize", "POST", headers=headers, payload=payload)
            self.assertEqual(response["status"], "200 OK")
            self.assertEqual(body["visibility"], "private")
            self.assertTrue(finalize.call_args.kwargs["profile_avatar"])
            for bad in ({"attested": False}, {"profileAvatar": False}, {"postJob": upload}):
                response, _ = self.request("/uploads/" + upload + "/finalize", "POST", headers=headers, payload=dict(payload, **bad))
                self.assertEqual(response["status"], "400 Bad Request")
            self.assertEqual(finalize.call_count, 1)

    def test_automatic_video_thumbnail_is_optional_and_private_avatar_cannot_attach_it(self):
        import base64
        from PIL import Image
        from unittest.mock import Mock, patch
        self.app.upload_storage = Mock()
        raw = io.BytesIO()
        Image.new("RGB", (320, 180), "blue").save(raw, format="JPEG")
        artwork = base64.b64encode(raw.getvalue()).decode()
        path = "/uploads/22222222-2222-4222-8222-222222222222/finalize"
        headers = {"Authorization":"Bearer valid","Idempotency-Key":"auto-poster-0001"}
        payload = {"sha256":"a"*64, "publishImmediately":True, "attested":True,
                   "automaticThumbnail":artwork}
        with patch("backend.mobster.direct_publication.direct_storage_ready",return_value=True), \
             patch("backend.mobster.http_api.PostgresUploadCoordinator.finalize",
                   return_value={"state":"verified","publicationState":"published"}) as finalize:
            response, _ = self.request(path,"POST",headers=headers,payload=payload)
            self.assertEqual(response["status"],"200 OK")
            with Image.open(io.BytesIO(finalize.call_args.kwargs["automatic_thumbnail"])) as image:
                self.assertEqual(image.size,(320,180))
            response, _ = self.request(path,"POST",headers=headers,
                                       payload=dict(payload,automaticThumbnail="bad bytes"))
            self.assertEqual(response["status"],"200 OK")
            self.assertNotIn("automatic_thumbnail",finalize.call_args.kwargs)
            response, _ = self.request(path,"POST",headers=headers,
                                       payload=dict(payload,profileAvatar=True))
            self.assertEqual(response["status"],"400 Bad Request")
            self.assertEqual(finalize.call_count,2)

    def test_audio_cover_finalize_http_normalizes_square_art(self):
        import base64
        from PIL import Image
        from unittest.mock import Mock, patch
        self.app.upload_storage = Mock()
        raw = io.BytesIO()
        Image.new("RGB",(320,320),"blue").save(raw,format="JPEG")
        cover = base64.b64encode(raw.getvalue()).decode()
        path = "/uploads/22222222-2222-4222-8222-222222222222/finalize"
        headers = {"Authorization":"Bearer valid","Idempotency-Key":"cover-upload-0001"}
        with patch("backend.mobster.direct_publication.direct_storage_ready",return_value=True), \
                patch("backend.mobster.http_api.PostgresUploadCoordinator.finalize",
                      return_value={"state":"verified","publicationState":"published"}) as finalize:
            response, _ = self.request(path,"POST",headers=headers,payload={
                "sha256":"a"*64,"publishImmediately":True,"attested":True,"customThumbnail":cover})
            self.assertEqual(response["status"],"200 OK")
            with Image.open(io.BytesIO(finalize.call_args.kwargs["custom_thumbnail"])) as art:
                self.assertEqual(art.size,(320,320))
                self.assertFalse(art.getexif())
            self.assertTrue(finalize.call_args.kwargs["attestation"])

    def test_library_mutation_replay_does_not_emit_duplicate_realtime_change(self):
        from unittest.mock import patch
        key="12345678-1234-4234-9234-123456789abc"
        headers={"Authorization":"Bearer valid","Idempotency-Key":key}
        payload={"action":"put","url":"https://youtu.be/abcdefghijk","title":"Video"}
        import os
        with patch.dict(os.environ,{"MOBSTER_LIBRARY_OUTBOX_ENABLED":"true"}), \
             patch("backend.mobster.library_service.change_entry_once",side_effect=[({"selected":True},False),({"selected":True},True)]) as change, \
             patch("backend.mobster.realtime_events.emit") as emit:
            for _ in range(2):
                response,body=self.request("/me/library/saved",method="POST",headers=headers,payload=payload)
                self.assertTrue(response["status"].startswith("200")); self.assertEqual(body,{"selected":True})
            self.assertEqual(change.call_count,2);self.assertEqual(emit.call_count,1)
            self.assertEqual(change.call_args.args[-1],key)
        with patch("backend.mobster.library_service.change_entry",return_value={"selected":True}) as legacy, \
             patch("backend.mobster.realtime_events.emit"):
            response,body=self.request("/me/library/saved",method="POST",headers={"Authorization":"Bearer valid"},payload=payload)
            self.assertTrue(response["status"].startswith("200"));legacy.assert_called_once()

    def test_library_mutation_receipts_capability_defaults_off(self):
        import os
        from unittest.mock import patch
        key="12345678-1234-4234-9234-123456789abc"
        headers={"Authorization":"Bearer valid","Idempotency-Key":key}
        with patch.dict(os.environ,{"MOBSTER_LIBRARY_OUTBOX_ENABLED":"false"}), \
             patch("backend.mobster.library_service.list_entries",return_value={"items":[],"nextCursor":None}), \
             patch("backend.mobster.library_service.change_entry_once") as change:
            response,body=self.request("/me/library/saved",headers=headers)
            self.assertTrue(response["status"].startswith("200"));self.assertFalse(body["mutationReceiptsEnabled"])
            response,body=self.request("/me/library/saved",method="POST",headers=headers,payload={"action":"clear"})
            self.assertTrue(response["status"].startswith("503"));self.assertEqual(body["code"],"library_outbox_disabled")
            change.assert_not_called()

    def test_private_library_entry_lookup_is_authenticated_and_not_paginated(self):
        from unittest.mock import patch
        key = "a"*64
        headers = {"Authorization": "Bearer valid"}
        with patch("backend.mobster.library_service.get_entry", return_value={"item": None}) as lookup:
            response, body = self.request("/me/library/history", query="entryKey="+key, headers=headers)
            self.assertTrue(response["status"].startswith("200")); self.assertEqual(body, {"item": None})
            lookup.assert_called_once_with(self.connections[-1], "11111111-1111-4111-8111-111111111111", "history", key)
            response, _ = self.request("/me/library/history", query="entryKey="+key+"&limit=5", headers=headers)
            self.assertTrue(response["status"].startswith("400"))
            response, _ = self.request("/me/library/history", query="entryKey="+key)
            self.assertTrue(response["status"].startswith("401"))
            self.assertEqual(lookup.call_count, 1)

    def test_music_library_returns_authorized_cover_only(self):
        from contextlib import nullcontext
        from unittest.mock import Mock, patch
        media = Mock()
        media.music_download_eligible_ids.return_value = set()
        self.app.media_delivery = media
        asset = "22222222-2222-4222-8222-222222222222"
        cover = "https://api.example/v1/media/custom-thumbnail/"+asset
        media.resolve_feed_page_urls.return_value = {0:{"thumbnail":cover}}
        result = {"items":[{"contentId":asset,"mediaType":"audio","sourceType":"catalogue_asset","hasThumbnail":True}]}
        with patch.object(FakeRepository,"get_music_library",return_value=result,create=True), \
                patch.object(FakeConnection,"transaction",return_value=nullcontext(),create=True):
            response, body = self.request("/music/library/recent",headers={"Authorization":"Bearer valid"})
        self.assertEqual(response["status"],"200 OK")
        self.assertEqual(body["items"][0]["thumbnailUrl"],cover)
        self.assertIsNone(body["items"][0]["mediaUrl"])
        self.assertEqual(media.resolve_feed_page_urls.call_args.args[1][0][3],("thumbnail",))

    def test_discussion_count_routes_are_authenticated_and_readonly(self):
        from unittest.mock import patch
        path = "/community/discussions/count"
        headers = {"Authorization": "Bearer valid"}
        payload = {"url": "https://youtu.be/abcdefghijk"}
        self.assertEqual(self.request(path, "POST", payload=payload)[0]["status"], "401 Unauthorized")
        self.assertEqual(self.request(path, "GET", headers=headers)[0]["status"], "405 Method Not Allowed")
        with patch("backend.mobster.discussion_targets.discussion_count", return_value={"commentCount": 0, "likeCount":0}) as lookup:
            response, body = self.request(path, "POST", headers=headers, payload=payload)
            self.assertEqual(response["status"], "200 OK")
            self.assertEqual(response["headers"]["Cache-Control"], "no-store")
            self.assertEqual(body, {"commentCount": 0, "likeCount":0})
            lookup.assert_called_once_with(self.connections[-1], "11111111-1111-4111-8111-111111111111", payload)

    def test_comment_gif_search_routes_authenticate_and_validate_query(self):
        from unittest.mock import patch
        path = "/community/comment-gifs/search"
        headers = {"Authorization": "Bearer valid"}
        query = "q=clap&page=0"
        self.assertEqual(self.request(path, query=query)[0]["status"], "401 Unauthorized")
        self.assertEqual(self.request(path, "POST", headers=headers)[0]["status"], "405 Method Not Allowed")
        self.assertEqual(self.request(path, query=query + "&q=x", headers=headers)[0]["status"], "400 Bad Request")
        self.assertEqual(self.request(path, query=query + "&provider=gifs_so", headers=headers)[0]["status"], "400 Bad Request")
        with patch("backend.mobster.comment_gifs.search_active", return_value={"items": [], "nextPage": None}) as search:
            response, payload = self.request(path, query=query, headers=headers)
            self.assertEqual(response["status"], "200 OK")
            self.assertEqual(response["headers"]["Cache-Control"], "no-store")
            self.assertEqual(payload, {"items": [], "nextPage": None})
            search.assert_called_once_with("clap", 0, account_id="11111111-1111-4111-8111-111111111111")
        self.assertEqual(self.connections, [])

    def test_comment_gif_recent_rejects_other_owner_and_loads_authenticated_history(self):
        from unittest.mock import patch
        path = "/community/comment-gifs/recent"
        headers = {"Authorization": "Bearer valid"}
        self.assertEqual(self.request(path)[0]["status"], "401 Unauthorized")
        self.assertEqual(self.request(path, headers=headers, query="accountId=x")[0]["status"], "400 Bad Request")
        with patch("backend.mobster.comment_gifs.active_provider", return_value="klipy"), patch(
                "backend.mobster.comment_service.recent_comment_gifs",
                return_value={"items": [{"provider": "klipy", "id": "clap"}]}) as recent:
            response, body = self.request(path, headers=headers)
            self.assertEqual(response["status"], "200 OK")
            self.assertEqual(body["items"][0]["id"], "clap")
            self.assertEqual(body["source"], "klipy")
            self.assertTrue(body["directClient"])
            recent.assert_called_once_with(self.connections[0], "11111111-1111-4111-8111-111111111111", "klipy")

    def test_klipy_client_key_endpoint_is_authenticated_no_store_and_owner_only(self):
        import os
        from unittest.mock import patch
        path = "/community/comment-gifs/client-config"
        headers = {"Authorization": "Bearer valid"}
        owner = "11111111-1111-4111-8111-111111111111"
        other = "22222222-2222-4222-8222-222222222222"
        env = {"MOBSTER_KLIPY_DEV_ACCOUNT_ID": owner,
               "MOBSTER_KLIPY_DEV_CLIENT_APP_KEY": "dev-http-fixture"}
        with patch.dict(os.environ, env, clear=True), patch(
                "backend.mobster.comment_gifs._read") as provider_read:
            response, payload = self.request(path)
            self.assertEqual(response["status"], "401 Unauthorized")
            self.assertNotIn("clientAppKey", payload)
            self.assertEqual(self.request(path, "POST", headers=headers)[0]["status"], "405 Method Not Allowed")
            self.assertEqual(self.request(path, headers=headers, query="accountId="+owner)[0]["status"], "400 Bad Request")
            response, payload = self.request(path, headers=headers)
            self.assertEqual(response["status"], "200 OK")
            self.assertEqual(response["headers"]["Cache-Control"], "no-store")
            self.assertEqual(payload["clientAppKey"], "dev-http-fixture")
            self.assertEqual(self.connections, [])
            # Old APK endpoints remain reference-only; never return a key.
            with patch("backend.mobster.comment_service.recent_comment_gifs", return_value={"items": []}):
                response, recent = self.request("/community/comment-gifs/recent", headers=headers)
                self.assertEqual(response["status"], "200 OK")
                self.assertTrue(recent["enabled"])
                self.assertNotIn("clientAppKey", recent)
            response, old_search = self.request("/community/comment-gifs/search", query="q=clap", headers=headers)
            self.assertEqual(response["status"], "200 OK")
            self.assertFalse(old_search["enabled"])
            self.assertNotIn("clientAppKey", old_search)
            os.environ["MOBSTER_KLIPY_DEV_ACCOUNT_ID"] = other
            self.assertEqual(self.request(path, headers=headers)[1], {"enabled": False})
            os.environ["MOBSTER_KLIPY_CLIENT_GIF_ENABLED"] = "1"
            self.assertEqual(self.request(path, headers=headers)[1], {"enabled": False})
            os.environ["MOBSTER_KLIPY_PRODUCTION_CLIENT_APP_KEY"] = "prod-http-fixture"
            self.assertEqual(self.request(path, headers=headers)[1]["clientAppKey"], "prod-http-fixture")
            provider_read.assert_not_called()

    def test_comment_gif_provider_failure_isolated(self):
        from unittest.mock import patch
        from backend.mobster.comment_gifs import GifProviderUnavailable
        with patch("backend.mobster.comment_gifs.search_active", side_effect=GifProviderUnavailable("upstream")):
            response, _ = self.request("/community/comment-gifs/search", query="q=clap",
                                        headers={"Authorization": "Bearer valid"})
        self.assertEqual(response["status"], "503 Service Unavailable")
        self.assertEqual(self.connections, [])

    def test_public_topics_route_is_mounted(self):
        response, body = self.request("/topics")
        self.assertEqual("200 OK", response["status"])
        self.assertEqual("Gaming", body["items"][0]["label"])

    def test_public_topic_cache_keeps_authentication_and_method_gate(self):
        from unittest.mock import Mock
        from backend.mobster.public_topic_cache import PublicTopicCache
        client = Mock()
        client.get.return_value = None
        self.app.public_topic_cache = PublicTopicCache(client, b"x" * 32)
        response, body = self.request("/topics")
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(response["headers"]["Cache-Control"], "no-store")
        self.assertEqual(len(self.connections), 1)
        self.assertEqual(self.connections[0].commits, 1)
        client.get.return_value = client.set.call_args.args[1]
        second, second_body = self.request("/topics")
        self.assertEqual(second_body, body)
        self.assertEqual(second["headers"], response["headers"])
        self.assertEqual(len(self.connections), 1)
        authenticated, authenticated_body = self.request("/topics", headers={"Authorization": "Bearer valid"})
        self.assertEqual(authenticated["status"], "200 OK")
        self.assertEqual(authenticated_body, body)
        self.assertEqual(len(self.connections), 1)
        calls = client.get.call_count
        bad, _ = self.request("/topics", headers={"Authorization": "Bearer invalid"})
        self.assertIn(bad["status"].split()[0], {"401", "403"})
        method, _ = self.request("/topics", method="POST")
        self.assertEqual(method["status"], "405 Method Not Allowed")
        self.assertEqual(client.get.call_count, calls)
        query, query_body = self.request("/topics", query="unused=1")
        self.assertEqual(query["status"], "200 OK")
        self.assertEqual(query_body, body)
        self.assertEqual(client.get.call_count, calls)
        self.assertEqual(len(self.connections), 2)

    def test_topic_cache_outage_runs_original_database_query(self):
        from unittest.mock import Mock
        from backend.mobster.public_topic_cache import PublicTopicCache
        client = Mock()
        client.get.side_effect = TimeoutError("fixture")
        self.app.public_topic_cache = PublicTopicCache(client, b"x" * 32)
        response, body = self.request("/topics")
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(body["items"][0]["label"], "Gaming")
        self.assertEqual(len(self.connections), 1)
        client.get.assert_called_once()
        client.set.assert_not_called()

    def test_phone_gate_blocks_old_signup_routes_and_preserves_login(self):
        self.app.auth_service = FakeAuthService()
        self.app.passkey_service = FakePasskeyService()
        self.app.phone_signup_required = True
        self.app.phone_signup_service = object()
        for path, payload in (
            ("/auth/accounts", {"credentialMethod": "passkey", "username": "creator_01"}),
            ("/auth/accounts", {"credentialMethod": "password", "username": "creator_01",
                                "password": "correct horse battery staple"}),
            ("/auth/passkeys/signup/verify", {"challengeId": "signup", "credential": {}}),
        ):
            with self.subTest(path=path, payload=payload):
                response, body = self.request(path, method="POST", payload=payload)
                self.assertEqual(response["status"], "403 Forbidden")
                self.assertEqual(body["code"], "phone_proof_required")
                self.assertEqual(self.connections[-1].commits, 0)
        self.app.phone_signup_service = None
        response, body = self.request("/auth/accounts", method="POST",
            payload={"credentialMethod":"passkey", "username":"creator_01"})
        self.assertEqual(response["status"], "503 Service Unavailable")
        self.assertEqual(body["code"], "sms_unavailable")
        response, _ = self.request("/auth/username-sessions", method="POST",
            payload={"username":"creator_01", "password":"correct horse battery staple"})
        self.assertEqual(response["status"], "200 OK")
        response, _ = self.request("/auth/passkeys/authentication/options", method="POST", payload={})
        self.assertEqual(response["status"], "200 OK")

    def test_email_signup_gate_blocks_old_signup_and_preserves_login(self):
        self.app.auth_service = FakeAuthService()
        self.app.passkey_service = FakePasskeyService()
        self.app.email_signup_required = True
        self.app.email_signup_service = object()
        for path, payload in (
            ("/auth/accounts", {"credentialMethod":"passkey","username":"creator_01"}),
            ("/auth/accounts", {"credentialMethod":"password","username":"creator_01","password":"correct horse battery staple"}),
            ("/auth/passkeys/signup/verify", {"challengeId":"signup","credential":{}}),
            ("/auth/usernames/availability", {"username":"creator_01"}),
        ):
            with self.subTest(path=path, payload=payload):
                response, body = self.request(path, method="POST", payload=payload)
                self.assertEqual(response["status"], "403 Forbidden")
                self.assertEqual(body["code"], "email_proof_required")
                self.assertEqual(self.connections[-1].commits, 0)
        self.app.phone_signup_required = True
        self.app.phone_signup_service = object()
        response, body = self.request("/auth/signup/phone/send", method="POST",
            payload={"phoneNumber":"+919876543210","requestId":"fixture"})
        self.assertEqual(response["status"], "503 Service Unavailable")
        self.app.email_signup_service = None
        response, body = self.request("/auth/signup/email/send", method="POST",
            payload={"email":"private@example.org","requestId":"fixture"})
        self.assertEqual(response["status"], "503 Service Unavailable")
        self.assertEqual(body["code"], "email_unavailable")
        response, body = self.request("/auth/accounts", method="POST",
            payload={"credentialMethod":"passkey","username":"creator_01","signupTicket":"fixture"})
        self.assertEqual(response["status"], "503 Service Unavailable")
        response, _ = self.request("/auth/username-sessions", method="POST",
            payload={"username":"creator_01","password":"correct horse battery staple"})
        self.assertEqual(response["status"], "200 OK")
        response, _ = self.request("/auth/passkeys/authentication/options", method="POST", payload={})
        self.assertEqual(response["status"], "200 OK")

    def test_email_routes_commit_reservation_and_attempts_without_leaking_proof(self):
        from unittest.mock import Mock
        self.app.auth_service = FakeAuthService()
        self.app.email_signup_required = True
        service = Mock()
        self.app.email_signup_service = service
        service.reserve.return_value = ("private@example.org", "sensitive 123456", "fixture")
        def send_reserved(connection, prepared):
            self.assertEqual(connection.commits, 1)
            self.assertEqual(prepared, service.reserve.return_value)
        service.send_reserved.side_effect = send_reserved
        response, body = self.request("/auth/signup/email/send", method="POST",
            payload={"email":"private@example.org","requestId":"fixture"})
        self.assertEqual(response["status"], "202 Accepted")
        self.assertEqual(body, {"accepted": True})
        self.assertEqual(self.connections[-1].commits, 2)
        service.verify.return_value = None
        response, body = self.request("/auth/signup/email/verify", method="POST",
            payload={"requestId":"fixture","code":"000001"})
        self.assertEqual(response["status"], "400 Bad Request")
        self.assertEqual(body["code"], "invalid_email_code")
        self.assertEqual(self.connections[-1].commits, 1)
        service.verify.return_value = "t"*43
        response, body = self.request("/auth/signup/email/verify", method="POST",
            payload={"requestId":"fixture","code":"123456"})
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(body, {"signupTicket":"t"*43})

    def test_password_account_creation_route_is_mounted(self):
        self.app.auth_service = FakeAuthService()
        response, body = self.request(
            "/auth/accounts", method="POST",
            payload={"username": "creator_01", "credentialMethod": "password",
                     "password": "correct horse battery staple"},
        )
        self.assertEqual(response["status"], "201 Created")
        self.assertEqual(body["accountId"], "11111111-1111-4111-8111-111111111111")
        self.assertEqual(self.connections[-1].commits, 1)

    def test_passkey_account_creation_fails_closed_until_webauthn_is_configured(self):
        self.app.auth_service = FakeAuthService()
        response, body = self.request(
            "/auth/accounts", method="POST",
            payload={"username": "creator_02", "credentialMethod": "passkey"},
        )
        self.assertEqual(response["status"], "503 Service Unavailable")
        self.assertEqual(body["code"], "passkey_unavailable")

    def test_username_session_route_returns_generic_invalid_credentials(self):
        self.app.auth_service = FakeAuthService()
        response, body = self.request(
            "/auth/username-sessions", method="POST",
            payload={"username": "creator_01", "password": "wrong password"},
        )
        self.assertEqual(response["status"], "401 Unauthorized")
        self.assertEqual(body["code"], "invalid_credentials")

    def test_refresh_route_is_mounted(self):
        self.app.auth_service = FakeAuthService()
        response, body = self.request(
            "/auth/refresh", method="POST", payload={"refreshToken": "r" * 64},
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(body["accessToken"], "c" * 64)




    def test_authenticated_user_can_list_credential_metadata(self):
        self.app.passkey_service = FakePasskeyService()
        response, body = self.request(
            "/me/credentials", method="GET",
            headers={"Authorization": "Bearer valid"},
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertTrue(body["passwordEnabled"])
        self.assertEqual(body["passkeys"][0]["displayName"], "Phone")

    def test_authenticated_user_can_revoke_own_passkey(self):
        self.app.passkey_service = FakePasskeyService()
        response, body = self.request(
            "/me/passkeys/Y3JlZA", method="DELETE",
            headers={"Authorization": "Bearer valid"},
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertTrue(body["revoked"])


    def test_cannot_remove_last_sign_in_method(self):
        self.app.passkey_service = FakePasskeyService()
        response, body = self.request(
            "/me/passkeys/last", method="DELETE",
            headers={"Authorization": "Bearer valid"},
        )
        self.assertEqual(response["status"], "409 Conflict")
        self.assertEqual(body["code"], "credential_conflict")

    def test_credential_inventory_requires_authentication(self):
        self.app.passkey_service = FakePasskeyService()
        response, body = self.request("/me/credentials", method="GET")
        self.assertEqual(response["status"], "401 Unauthorized")


    def test_authenticated_recovery_email_request_sends_single_use_link(self):
        self.app.auth_service = FakeAuthService()
        self.app.recovery_service = FakeRecoveryService()
        response, body = self.request(
            "/auth/recovery-contacts", method="POST",
            headers={"Authorization": "Bearer valid"},
            payload={"email": "person@example.com"},
        )
        self.assertEqual(response["status"], "202 Accepted")
        self.assertTrue(body["accepted"])
        self.assertEqual(len(self.app.recovery_service.delivered), 1)

    def test_recovery_link_consumption_is_public_and_single_use(self):
        self.app.auth_service = FakeAuthService()
        self.app.recovery_service = FakeRecoveryService()
        response, body = self.request(
            "/auth/recovery-links/consume", method="POST",
            payload={"token": "one-time-token"},
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertTrue(body["verified"])

    def test_logout_revokes_authenticated_session(self):
        self.app.auth_service = FakeAuthService()
        response, body = self.request(
            "/auth/logout", method="POST",
            headers={"Authorization": "Bearer valid"}, payload={},
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertTrue(body["revoked"])

    def test_passkey_first_account_creation_is_mounted(self):
        self.app.auth_service = FakeAuthService()
        self.app.passkey_service = FakePasskeyService()
        response, body = self.request(
            "/auth/accounts", method="POST",
            payload={"username": "creator_passkey", "credentialMethod": "passkey"},
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(body["challengeId"], "signup")
        self.assertNotIn("accessToken", body)
        self.assertNotIn("refreshToken", body)

    def test_authenticated_passkey_registration_options_and_verify(self):
        self.app.auth_service = FakeAuthService()
        self.app.passkey_service = FakePasskeyService()
        response, body = self.request(
            "/auth/passkeys/registration/options", method="POST",
            headers={"Authorization": "Bearer valid"}, payload={},
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(body["challengeId"], "challenge-registration")
        response, body = self.request(
            "/auth/passkeys/registration/verify", method="POST",
            headers={"Authorization": "Bearer valid"},
            payload={"challengeId": "challenge-registration", "credential": {"id": "cred"}},
        )
        self.assertEqual(response["status"], "201 Created")
        self.assertTrue(body["registered"])

    def test_passkey_authentication_options_and_verify(self):
        self.app.auth_service = FakeAuthService()
        self.app.passkey_service = FakePasskeyService()
        response, body = self.request(
            "/auth/passkeys/authentication/options", method="POST",
            payload={"username": "creator_01"},
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(body["challengeId"], "challenge-auth")
        response, body = self.request(
            "/auth/passkeys/authentication/verify", method="POST",
            payload={"challengeId": "challenge-auth", "credential": {"id": "cred"}},
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(body["accessToken"], "z" * 64)

    def test_passkey_registration_options_requires_authenticated_session(self):
        self.app.auth_service = FakeAuthService()
        self.app.passkey_service = FakePasskeyService()
        response, body = self.request(
            "/auth/passkeys/registration/options", method="POST", payload={},
        )
        self.assertEqual(response["status"], "401 Unauthorized")
        self.assertEqual(body["code"], "unauthorized")

    def test_creator_can_submit_asset_rights_attestation(self):
        response, body = self.request(
            "/catalogue/assets/22222222-2222-4222-8222-222222222222/rights-declarations",
            method="POST", headers={"Authorization": "Bearer valid", "Idempotency-Key": "rights-key-0000001"},
            payload={"rightsBasis": "licensed", "statementVersion": "v1", "attested": True},
        )
        self.assertEqual(response["status"], "201 Created")
        self.assertEqual(body["reviewState"], "pending")

    def test_asset_publication_requires_authentication_and_idempotency_key(self):
        response, _ = self.request(
            "/catalogue/assets/22222222-2222-4222-8222-222222222222/publish",
            method="POST", headers={"Authorization": "Bearer valid"},
        )
        self.assertEqual(response["status"], "400 Bad Request")

    def test_owner_asset_status_endpoint_is_mounted(self):
        response, body = self.request(
            "/catalogue/assets/22222222-2222-4222-8222-222222222222",
            headers={"Authorization": "Bearer valid"},
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertFalse(body["publishable"])

    def test_moderation_queue_is_mounted(self):
        response, body = self.request(
            "/moderation/catalogue-assets", headers={"Authorization": "Bearer valid"}
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(body["items"], [])

    def test_anonymous_feed_issues_session_and_disables_caching(self):
        response, body = self.request()
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(body["feedSessionToken"], "new-session-token")
        self.assertEqual(response["headers"]["Cache-Control"], "no-store")
        self.assertTrue(self.connections[-1].closed)
        self.assertEqual(self.connections[-1].commits, 1)

    def test_feed_media_delivery_uses_attachment_and_accepts_only_https_urls(self):
        delivery = FakeMediaDelivery("https://cdn.example.invalid/signed/image.jpg")
        app = FeedHttpApi(
            lambda: FakeConnection(), b"x" * 32, lambda token: None,
            repository_factory=MediaFeedRepository, media_delivery=delivery,
        )
        body = self.request_with_app(app, "/feed")
        item = body["items"][0]
        self.assertEqual(item["mediaUrl"], "https://cdn.example.invalid/signed/image.jpg")
        self.assertEqual(item["thumbnailUrl"], "https://cdn.example.invalid/signed/image.jpg")
        self.assertEqual(delivery.calls[0][0], "33333333-3333-4333-8333-333333333333")
        self.assertEqual(delivery.calls[0][2], 300)

    def test_feed_inline_delivery_uses_one_call_and_validates_each_url(self):
        delivery = FakeInlineMediaDelivery({
            "media": "https://cdn.example.invalid/signed/image.jpg",
            "thumbnail": "http://cdn.example.invalid/private.jpg",
        })
        app = FeedHttpApi(
            lambda: FakeConnection(), b"x" * 32, lambda token: None,
            repository_factory=MediaFeedRepository, media_delivery=delivery,
        )
        item = self.request_with_app(app, "/feed")["items"][0]
        self.assertEqual(item["mediaUrl"], "https://cdn.example.invalid/signed/image.jpg")
        self.assertIsNone(item["thumbnailUrl"])
        self.assertEqual(delivery.inline_calls, [(
            "33333333-3333-4333-8333-333333333333", ("media", "thumbnail"), 300, None,
        )])
        self.assertEqual(delivery.calls, [])

    def test_native_metadata_only_feed_skips_unused_eager_grants(self):
        for surface in ("home", "shorts"):
            delivery = FakeInlineMediaDelivery({"media": "https://cdn.example.invalid/image.jpg"})
            def never_batch(*args, **kwargs):
                self.fail("metadata-only request must not call the media signer")
            delivery.resolve_feed_page_urls = never_batch
            app = FeedHttpApi(lambda: FakeConnection(), b"x" * 32, lambda token: None,
                repository_factory=MediaFeedRepository, media_delivery=delivery)
            result = self.request_with_app(app, "/feed", query="surface=" + surface,
                headers={"X-Mobster-Feed-Metadata-Only": "1"})
            self.assertEqual(result["feedSessionToken"], "new-session-token")
            self.assertEqual(result["items"][0]["attachmentContentId"], "33333333-3333-4333-8333-333333333333")
            self.assertIsNone(result["items"][0]["mediaUrl"])
            self.assertIsNone(result["items"][0]["thumbnailUrl"])
            self.assertEqual(delivery.inline_calls, [])
            self.assertEqual(delivery.calls, [])

    def test_metadata_only_opt_in_is_explicit_and_legacy_feed_keeps_grants(self):
        delivery = FakeInlineMediaDelivery({"media": "https://cdn.example.invalid/image.jpg"})
        app = FeedHttpApi(lambda: FakeConnection(), b"x" * 32, lambda token: None,
            repository_factory=MediaFeedRepository, media_delivery=delivery)
        result = self.request_with_app(app, "/feed", query="surface=home",
            headers={"X-Mobster-Feed-Metadata-Only": "0"})
        self.assertEqual(result["items"][0]["mediaUrl"], "https://cdn.example.invalid/image.jpg")
        self.assertEqual(len(delivery.inline_calls), 1)

    def test_metadata_only_header_does_not_change_music_cover_contract(self):
        class MusicFeedRepository(MediaFeedRepository):
            def get_ranked_feed(self, **kwargs):
                result = super().get_ranked_feed(**kwargs)
                result["items"][0].update(mediaType="audio", hasThumbnail=True, sourceType="catalogue_asset")
                return result
        cover = "https://cdn.example.invalid/cover.jpg"
        delivery = FakeInlineMediaDelivery({"thumbnail": cover})
        app = FeedHttpApi(lambda: FakeConnection(), b"x" * 32, lambda token: None,
            repository_factory=MusicFeedRepository, media_delivery=delivery)
        item = self.request_with_app(app, "/feed", query="surface=music",
            headers={"X-Mobster-Feed-Metadata-Only": "1"})["items"][0]
        self.assertEqual(item["thumbnailUrl"], cover)
        self.assertEqual(delivery.inline_calls[0][1], ("thumbnail",))
        self.assertIsNone(item["mediaUrl"])

    def test_feed_inline_delivery_failure_never_replays_individual_grants(self):
        for unavailable in (OSError("storage unavailable"), None, {}):
            delivery = FakeInlineMediaDelivery(unavailable)
            app = FeedHttpApi(
                lambda: FakeConnection(), b"x" * 32, lambda token: None,
                repository_factory=MediaFeedRepository, media_delivery=delivery,
            )
            item = self.request_with_app(app, "/feed")["items"][0]
            self.assertIsNone(item["mediaUrl"])
            self.assertIsNone(item["thumbnailUrl"])
            self.assertEqual(len(delivery.inline_calls), 1)
            self.assertEqual(delivery.calls, [])

    def test_feed_page_adapter_is_preferred_and_urls_are_checked(self):
        delivery = FakeInlineMediaDelivery({})
        requests_seen = []
        def batch(connection, requests, *, expires_in_seconds, account_id):
            requests_seen.extend(requests)
            return {0: {"media": "https://cdn.example.invalid/image.jpg",
                        "thumbnail": "http://cdn.example.invalid/unsafe.jpg"}}
        delivery.resolve_feed_page_urls = batch
        app = FeedHttpApi(lambda: FakeConnection(), b"x" * 32, lambda token: None,
            repository_factory=MediaFeedRepository, media_delivery=delivery)
        item = self.request_with_app(app, "/feed")["items"][0]
        self.assertEqual(item["mediaUrl"], "https://cdn.example.invalid/image.jpg")
        self.assertIsNone(item["thumbnailUrl"])
        self.assertEqual(requests_seen[0][:2], (0, "33333333-3333-4333-8333-333333333333"))
        self.assertEqual(delivery.inline_calls, [])
        self.assertEqual(delivery.calls, [])

    def test_failed_page_adapter_never_replays_grants(self):
        delivery = FakeInlineMediaDelivery({"media": "https://cdn.example.invalid/image.jpg"})
        def fail(*args, **kwargs):
            raise OSError("unavailable")
        delivery.resolve_feed_page_urls = fail
        app = FeedHttpApi(lambda: FakeConnection(), b"x" * 32, lambda token: None,
            repository_factory=MediaFeedRepository, media_delivery=delivery)
        item = self.request_with_app(app, "/feed")["items"][0]
        self.assertIsNone(item["mediaUrl"])
        self.assertIsNone(item["thumbnailUrl"])
        self.assertEqual(delivery.inline_calls, [])
        self.assertEqual(delivery.calls, [])

    def test_feed_media_delivery_rejects_plain_http_urls(self):
        delivery = FakeMediaDelivery("http://cdn.example.invalid/private.jpg")
        app = FeedHttpApi(
            lambda: FakeConnection(), b"x" * 32, lambda token: None,
            repository_factory=MediaFeedRepository, media_delivery=delivery,
        )
        body = self.request_with_app(app, "/feed")
        self.assertIsNone(body["items"][0]["mediaUrl"])

    def test_feed_media_delivery_rejects_embedded_credentials_and_fragments(self):
        for unsafe in (
            "https://user:secret@cdn.example.invalid/image.jpg",
            "https://cdn.example.invalid/image.jpg#fragment",
        ):
            app = FeedHttpApi(
                lambda: FakeConnection(), b"x" * 32, lambda token: None,
                repository_factory=MediaFeedRepository,
                media_delivery=FakeMediaDelivery(unsafe),
            )
            body = self.request_with_app(app, "/feed")
            self.assertIsNone(body["items"][0]["mediaUrl"])

    def request_with_app(self, app, path, query="", headers=None):
        environ = {
            "REQUEST_METHOD": "GET", "PATH_INFO": path, "QUERY_STRING": query,
            "CONTENT_LENGTH": "0", "CONTENT_TYPE": "", "wsgi.input": io.BytesIO(b""),
        }
        for name, value in (headers or {}).items():
            environ["HTTP_" + name.upper().replace("-", "_")] = value
        captured = {}
        def start_response(status, headers):
            captured["status"] = status
        raw = b"".join(app(environ, start_response))
        self.assertEqual(captured["status"], "200 OK")
        return json.loads(raw.decode())

    def test_authenticated_feed_passes_verified_account(self):
        response, _ = self.request(headers={"Authorization": "Bearer valid"})
        self.assertEqual(response["status"], "200 OK")

    def test_invalid_bearer_is_rejected(self):
        response, body = self.request(headers={"Authorization": "Bearer expired"})
        self.assertEqual(response["status"], "401 Unauthorized")
        self.assertEqual(body["title"], "Unauthorized")

    def test_feedback_route_requires_feed_session_header(self):
        response, body = self.request(
            path="/feed/feedback", query="contentIds=00000000-0000-0000-0000-000000000001"
        )
        self.assertEqual(response["status"], "401 Unauthorized")
        self.assertEqual(body["title"], "Unauthorized")

    def test_feedback_route_returns_only_requested_session_state(self):
        response, body = self.request(
            path="/feed/feedback",
            query="contentIds=00000000-0000-0000-0000-000000000001",
            headers={"Authorization": "Bearer valid", "X-Feed-Session": "bound-session"},
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertTrue(body["items"][0]["liked"])
        self.assertEqual(self.connections[-1].commits, 1)

    def test_event_route_requires_session_header(self):
        response, _ = self.request(path="/feed/events", method="POST", payload={"events": []})
        self.assertEqual(response["status"], "401 Unauthorized")

    def test_event_route_passes_verified_account_and_batch(self):
        response, body = self.request(
            path="/feed/events",
            method="POST",
            headers={"Authorization": "Bearer valid", "X-Feed-Session": "bound-session"},
            payload={"events": [{"eventId": "event-123"}]},
        )
        self.assertEqual(response["status"], "202 Accepted")
        self.assertEqual(body["accepted"], 1)
        self.assertEqual(body["accountId"], "11111111-1111-4111-8111-111111111111")
        self.assertEqual(self.connections[-1].commits, 1)

    def test_oversized_event_batch_payload_returns_413(self):
        response, body = self.request(
            path="/feed/events",
            method="POST",
            headers={"X-Feed-Session": "anonymous-feed-session-token"},
            payload={"events": [], "padding": "x" * 66000},
        )
        self.assertEqual(response["status"], "413 Payload Too Large")
        self.assertEqual(body["status"], 413)
        self.assertGreaterEqual(self.connections[-1].rollbacks, 1)

    def test_event_route_requires_json_content_type(self):
        environ = {
            "REQUEST_METHOD": "POST",
            "PATH_INFO": "/feed/events",
            "CONTENT_LENGTH": "2",
            "CONTENT_TYPE": "text/plain",
            "HTTP_X_FEED_SESSION": "anonymous-feed-session-token",
            "wsgi.input": io.BytesIO(b"{}"),
        }
        captured = {}
        def start_response(status, headers):
            captured["status"] = status
        b"".join(self.app(environ, start_response))
        self.assertEqual(captured["status"], "400 Bad Request")

    def test_rejects_unsupported_surface_and_wrong_method(self):
        response, _ = self.request(query="surface=unknown")
        self.assertEqual(response["status"], "400 Bad Request")
        response, _ = self.request(method="POST")
        self.assertEqual(response["status"], "405 Method Not Allowed")

    def test_social_post_requires_authentication(self):
        response, body = self.request(
            path="/social/posts", method="POST",
            payload={"postType": "text", "body": "Hello", "visibility": "public"},
        )
        self.assertEqual(response["status"], "401 Unauthorized")
        self.assertEqual(body["code"], "unauthorized")
        self.assertGreaterEqual(self.connections[-1].rollbacks, 1)

    def test_authenticated_creator_can_publish_text_post(self):
        response, body = self.request(
            path="/social/posts", method="POST",
            headers={"Authorization": "Bearer valid", "Idempotency-Key": "text-post-create-0001"},
            payload={"postType": "text", "body": "A public text post", "visibility": "public"},
        )
        self.assertEqual(response["status"], "201 Created")
        self.assertEqual(body["postType"], "text")
        self.assertEqual(body["creatorId"], "11111111-1111-4111-8111-111111111111")
        self.assertEqual(self.connections[-1].commits, 1)

    def test_social_post_requires_idempotency_key(self):
        response, body = self.request(
            path="/social/posts", method="POST",
            headers={"Authorization": "Bearer valid"},
            payload={"postType": "text", "body": "Hello", "visibility": "public"},
        )
        self.assertEqual(response["status"], "400 Bad Request")
        self.assertEqual(body["code"], "invalid_request")

    def test_social_post_rejects_unknown_fields(self):
        response, _ = self.request(
            path="/social/posts", method="POST",
            headers={"Authorization": "Bearer valid", "Idempotency-Key": "text-post-create-0002"},
            payload={"postType": "text", "body": "Hello", "visibility": "public",
                     "attachmentMimeType": "image/png"},
        )
        self.assertEqual(response["status"], "400 Bad Request")
        self.assertGreaterEqual(self.connections[-1].rollbacks, 1)

    def test_rights_declaration_requires_authentication(self):
        response, body = self.request(
            path="/social/posts/22222222-2222-4222-8222-222222222222/rights-declarations",
            method="POST",
            headers={"Idempotency-Key": "rights-declaration-0001"},
            payload={"rightsBasis": "original", "statementVersion": "v1", "attested": True},
        )
        self.assertEqual(response["status"], "401 Unauthorized")
        self.assertEqual(body["code"], "unauthorized")

    def test_creator_can_submit_rights_declaration(self):
        response, body = self.request(
            path="/social/posts/22222222-2222-4222-8222-222222222222/rights-declarations",
            method="POST",
            headers={"Authorization": "Bearer valid", "Idempotency-Key": "rights-declaration-0001"},
            payload={"rightsBasis": "licensed", "rightsDetail": "Licensed from the creator",
                     "statementVersion": "v1", "attested": True},
        )
        self.assertEqual(response["status"], "201 Created")
        self.assertEqual(body["reviewState"], "pending")
        self.assertEqual(body["rightsBasis"], "licensed")
        self.assertEqual(self.connections[-1].commits, 1)

    def test_rights_declaration_requires_explicit_attestation(self):
        response, body = self.request(
            path="/social/posts/22222222-2222-4222-8222-222222222222/rights-declarations",
            method="POST",
            headers={"Authorization": "Bearer valid", "Idempotency-Key": "rights-declaration-0002"},
            payload={"rightsBasis": "original", "statementVersion": "v1", "attested": False},
        )
        self.assertEqual(response["status"], "400 Bad Request")
        self.assertEqual(body["code"], "invalid_request")

    def test_moderator_can_list_pending_rights_declarations(self):
        response, body = self.request(
            path="/moderation/rights-declarations",
            headers={"Authorization": "Bearer valid"},
            query="limit=10",
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(len(body["items"]), 1)

    def test_moderator_can_list_pending_social_posts(self):
        response, body = self.request(
            path="/moderation/social-posts",
            headers={"Authorization": "Bearer valid"},
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(body["items"][0]["postId"], "22222222-2222-4222-8222-222222222222")

    def test_moderator_can_remove_social_post(self):
        response, body = self.request(
            path="/moderation/social-posts/22222222-2222-4222-8222-222222222222",
            method="PATCH",
            headers={"Authorization": "Bearer valid"},
            payload={"decision": "removed", "reviewNote": "Policy violation"},
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(body["moderationState"], "removed")
        self.assertEqual(body["publicationState"], "withdrawn")

    def test_upload_session_requires_authentication(self):
        response, body = self.request(
            path="/uploads",
            method="POST",
            payload={
                "displayName": "file.zip",
                "declaredMimeType": "application/zip",
                "sizeBytes": 1024,
                "visibility": "private",
            },
            headers={"Idempotency-Key": "upload-create-key-0001"},
        )
        self.assertEqual(response["status"], "401 Unauthorized")
        self.assertEqual(body["code"], "unauthorized")

    def test_upload_session_fails_closed_without_storage_provider(self):
        response, body = self.request(
            path="/uploads",
            method="POST",
            payload={
                "displayName": "file.zip",
                "declaredMimeType": "application/zip",
                "sizeBytes": 1024,
                "visibility": "private",
            },
            headers={
                "Authorization": "Bearer valid",
                "Idempotency-Key": "upload-create-key-0001",
            },
        )
        self.assertEqual(response["status"], "503 Service Unavailable")
        self.assertEqual(body["code"], "upload_storage_unavailable")

    def test_rights_review_requires_authentication(self):
        response, body = self.request(
            path="/moderation/rights-declarations/55555555-5555-4555-8555-555555555555",
            method="PATCH",
            payload={"decision": "accepted"},
        )
        self.assertEqual(response["status"], "401 Unauthorized")
        self.assertEqual(body["code"], "unauthorized")

    def test_moderator_can_accept_rights_declaration(self):
        response, body = self.request(
            path="/moderation/rights-declarations/55555555-5555-4555-8555-555555555555",
            method="PATCH",
            headers={"Authorization": "Bearer valid"},
            payload={"decision": "accepted", "reviewNote": "License evidence checked"},
        )
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(body["rightsState"], "cleared")
        self.assertEqual(body["reviewState"], "accepted")

    def test_unknown_route_is_not_found(self):
        response, _ = self.request(path="/v1/not-a-route")
        self.assertEqual(response["status"], "404 Not Found")


if __name__ == "__main__":
    unittest.main()
