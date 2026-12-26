"""Feature-gated creator storage consent API.

No bucket creation, billing activation or public upload authorization here.
Provider credentials are never returned to the app. The browser callback
returns a static completion page; authenticated clients re-fetch their status.
"""
from __future__ import annotations

import os
import re
import time
from urllib.parse import parse_qs, urlsplit

import requests

from .creator_cloud_onboarding import (
    CloudConsentError, begin_cloudflare_consent, exchange_cloudflare_code,
    storage_options, refresh_cloudflare_credentials, CloudReauthorizationRequired,
)
from .creator_b2_onboarding import B2ConnectionError
from .creator_cloud_store import (CredentialVault, CreatorCloudStore,
    list_local_standard_connections, disconnect_standard_local)

from .terabox import ROOT as TB_ROOT, ACTIONS as TB_ACTIONS, disconnect_local, list_local_connections

OPTIONS = "/me/storage/connections"
START = "/me/storage/cloudflare/connect"
CALLBACK = "/storage/cloudflare/callback"
PREFLIGHT = "/me/storage/cloudflare/preflight"
B2_CONNECT = "/me/storage/backblaze/connect"
UPLOAD_POLICY = "/me/uploads/policy"
DISCONNECT = {"/me/storage/backblaze/disconnect": "backblaze_b2",
              "/me/storage/cloudflare/disconnect": "cloudflare_r2"}
ROUTES = {OPTIONS, START, CALLBACK, PREFLIGHT, B2_CONNECT, UPLOAD_POLICY} | set(DISCONNECT) | {TB_ROOT + action for action in TB_ACTIONS}
CF_ACCOUNTS = "https://api.cloudflare.com/client/v4/accounts"
_ACCOUNT = re.compile(r"^[a-f0-9]{32}$")


def verified_single_account(access_token, *, http_get=requests.get):
    """Never take a provider account ID from client input or a decoded JWT."""
    try:
        reply = http_get(CF_ACCOUNTS, headers={"Authorization": "Bearer " + access_token},
                         params={"page": 1, "per_page": 5},
                         timeout=(5, 15), allow_redirects=False)
        if reply.status_code != 200:
            raise CloudConsentError("cloud account verification unavailable")
        data = reply.json()
        rows = data["result"]
        info = data["result_info"]
        if (data.get("success") is not True or not isinstance(rows, list)
                or len(rows) != 1 or info.get("total_count") != 1):
            raise CloudConsentError("authorize exactly one Cloudflare account")
        subject = rows[0]["id"]
        if not isinstance(subject, str) or not _ACCOUNT.fullmatch(subject):
            raise CloudConsentError("cloud account verification unavailable")
        return subject
    except CloudConsentError:
        raise
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        raise CloudConsentError("cloud account verification unavailable") from None


class CreatorCloudService:
    def __init__(self, store, *, client_id, client_secret, redirect_uri, scopes,
                 exchange=exchange_cloudflare_code, verify_account=verified_single_account):
        self.store = store
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.scopes = scopes
        self.exchange = exchange
        self.verify_account = verify_account

    @classmethod
    def from_environment(cls, connection_factory):
        if os.getenv("MOBSTER_CREATOR_CLOUD_CONSENT_ENABLED") != "true":
            return None
        client_id = os.getenv("MOBSTER_CF_OAUTH_CLIENT_ID", "").strip()
        secret = os.getenv("MOBSTER_CF_OAUTH_CLIENT_SECRET", "").strip()
        redirect = os.getenv("MOBSTER_CF_OAUTH_REDIRECT_URI", "").strip()
        scopes = os.getenv("MOBSTER_CF_OAUTH_SCOPES", "").split()
        try:
            parts = urlsplit(redirect)
            if (not client_id or not secret or "account.read" not in scopes
                    or "offline_access" not in scopes or parts.path != "/v1" + CALLBACK):
                return None
            # Validate configuration without starting a stored attempt.
            begin_cloudflare_consent("00000000-0000-0000-0000-000000000001",
                client_id=client_id, redirect_uri=redirect, scopes=scopes)
            vault = CredentialVault.from_environment()
        except (CloudConsentError, ValueError):
            return None
        return cls(CreatorCloudStore(connection_factory, vault), client_id=client_id,
                   client_secret=secret, redirect_uri=redirect, scopes=scopes)

    def options(self, owner):
        return {"options": storage_options(cloudflare_ready=True),
                "connections": self.store.list_connections(owner)}

    def start(self, owner):
        attempt = begin_cloudflare_consent(owner, client_id=self.client_id,
            redirect_uri=self.redirect_uri, scopes=self.scopes)
        self.store.save_attempt(attempt)
        return {"authorizationUrl": attempt.authorization_url, "expiresInSeconds": 600}

    def preflight(self, owner, connection_id):
        from .creator_r2_preflight import inspect_r2_access
        def refresh(token):
            updated = refresh_cloudflare_credentials(client_id=self.client_id,
                client_secret=self.client_secret, refresh_token=token)
            return updated
        try:
            provider, subject, credentials = self.store.refresh_authorization(
                owner, connection_id, refresh)
        except CloudReauthorizationRequired:
            return {"state": "reauthorization_required", "bucketConfigured": False,
                    "publicUploadAvailable": False, "availableBytes": None,
                    "effectiveUploadLimitBytes": 0}
        return inspect_r2_access(owner=owner, connection_id=connection_id,
            provider_subject=subject, credentials=credentials)

    def callback(self, raw_query):
        if not isinstance(raw_query, str) or len(raw_query) > 8192:
            raise CloudConsentError("invalid authorization")
        try:
            query = parse_qs(raw_query, keep_blank_values=True, max_num_fields=8)
        except ValueError:
            raise CloudConsentError("invalid authorization") from None
        if (set(query) - {"state", "code", "error", "error_description", "error_uri", "iss"}
                or any(len(v) != 1 for v in query.values()) or "state" not in query):
            raise CloudConsentError("invalid authorization")
        if "iss" in query and query["iss"][0] != "https://dash.cloudflare.com":
            raise CloudConsentError("invalid authorization")
        owner, verifier = self.store.consume_attempt(query["state"][0])
        if "error" in query or not query.get("code", [""])[0]:
            raise CloudConsentError("authorization cancelled or unavailable")
        credentials = self.exchange(client_id=self.client_id, client_secret=self.client_secret,
            redirect_uri=self.redirect_uri, code=query["code"][0], verifier=verifier)
        subject = self.verify_account(credentials["access_token"])
        credentials = dict(credentials, expires_at=int(time.time()) + credentials["expires_in"])
        self.store.save_authorization(owner, "cloudflare_r2", subject, credentials)


def _completion(start_response, success):
    # No tokens, state, account identifiers, remote assets or query echoes.
    title = "Cloud account authorized" if success else "Cloud connection not completed"
    text = ("Return to Mobster to continue storage setup." if success
            else "Return to Mobster and try connecting again.")
    body = ("<!doctype html><html lang='en'><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>" + title + "</title><h1>" + title + "</h1><p>" + text + "</p></html>").encode()
    start_response("200 OK" if success else "400 Bad Request", [
        ("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
        ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"),
        ("X-Content-Type-Options", "nosniff"),
    ])
    return [body]


def connect_backblaze(store, owner, payload):
    from .creator_b2_onboarding import authorize_b2, b2_readiness
    if set(payload) != {"keyId", "applicationKey"}:
        raise CloudConsentError("invalid connection request")
    result = authorize_b2(owner, key_id=payload["keyId"],
                          application_key=payload["applicationKey"], require_write=False)
    credentials = {"key_id": payload["keyId"], "application_key": payload["applicationKey"],
                   "bucket_id": result.bucket_id, "bucket_name": result.bucket_name,
                   "prefix": result.prefix, "s3_endpoint": result.s3_endpoint,
                   "region": result.region, "capabilities": list(result.capabilities)}
    connection = store.save_authorization(owner, "backblaze_b2", result.account_id, credentials)
    return dict(b2_readiness(), connectionId=connection, provider="backblaze_b2")


def dispatch(api, environ, start_response, request_id):
    path, method = environ.get("PATH_INFO"), environ.get("REQUEST_METHOD", "GET").upper()
    def respond(status, code, title):
        return api._response(start_response, status,
            api._problem(request_id, int(status[:3]), code, title))
    if method != ("POST" if path.startswith(TB_ROOT) or path in ({START, PREFLIGHT, B2_CONNECT} | set(DISCONNECT)) else "GET"):
        return respond("405 Method Not Allowed", "method_not_allowed", "Method not allowed")
    try:
        service = CreatorCloudService.from_environment(api.connection_factory)
        if path == CALLBACK:
            if service is None:
                return _completion(start_response, False)
            service.callback(environ.get("QUERY_STRING", ""))
            return _completion(start_response, True)
        owner = api._account_id(environ)
        if not owner:
            raise PermissionError("sign-in required")
        if environ.get("QUERY_STRING"):
            raise CloudConsentError("unexpected query")
        if path in DISCONNECT:
            data = api._read_json(environ)
            if set(data) != {"connectionId"} or not isinstance(data["connectionId"], str):
                raise CloudConsentError("invalid connection request")
            return api._response(start_response, "200 OK", disconnect_standard_local(
                api.connection_factory, owner, DISCONNECT[path], data["connectionId"]))
        if path == UPLOAD_POLICY:
            from .upload_policy import platform_upload_policy
            with api.connection_factory() as db:
                payload = platform_upload_policy(db, owner, api.upload_storage, api.upload_max_size_bytes)
            from .creator_upload_policy import creator_upload_options
            choices = creator_upload_options(api,owner)
            payload["creatorConnections"] = choices
            payload["creatorCloudUploadAvailable"] = any(c["maxUploadBytes"]>0 for c in choices)
            return api._response(start_response, "200 OK", payload)
        terabox = vars(api).get("terabox")
        if path.startswith(TB_ROOT):
            if path == TB_ROOT + "disconnect":
                data = api._read_json(environ)
                if set(data) != {"connectionId"}:
                    raise CloudConsentError("invalid connection request")
                return api._response(start_response, "200 OK",
                                     disconnect_local(api.connection_factory, owner, data["connectionId"]))
            if terabox is None:
                return respond("503 Service Unavailable", "storage_unavailable", "TeraBox unavailable")
            data = terabox.action(owner, path[len(TB_ROOT):], api._read_json(environ))
            return api._response(start_response, "200 OK", data)
        # Separate opt-in for supervised B2 linking; not public upload readiness.
        # The owner-only development mode verifies scoped keys and local revocation.
        # Neither mode enables public uploads; those require verified spending controls.
        b2_store = None
        if (os.getenv("MOBSTER_CREATOR_B2_LINK_ENABLED") == "true"
                or str(owner) == os.getenv("MOBSTER_CREATOR_B2_DEV_ACCOUNT_ID", "").strip()):
            try:
                b2_store = CreatorCloudStore(api.connection_factory, CredentialVault.from_environment())
            except CloudConsentError:
                pass
        if path == OPTIONS:
            payload = service.options(owner) if service else {
                "options": storage_options(), "connections": []}
            if b2_store:
                from .creator_b2_onboarding import creator_prefix
                payload = {"options": storage_options(cloudflare_ready=service is not None,
                            backblaze_ready=True),
                           "connections": b2_store.list_connections(owner),
                           "backblazePrefix": creator_prefix(owner)}
            if terabox:
                payload["connections"] = terabox.store.list_connections(owner)
            else:
                # Existing owner connections can be revoked while the
                # provider feature, encryption key or client credentials
                # are unavailable. Do not advertise new connection/upload.
                payload["connections"] = [c for c in payload["connections"] if c["provider"] != "terabox"]
                payload["connections"].extend(list_local_connections(api.connection_factory, owner))
            payload["connections"] = [c for c in payload["connections"] if c["provider"] == "terabox"]
            payload["connections"].extend(list_local_standard_connections(api.connection_factory, owner))
            payload["options"].insert(0, {"id":"terabox", "name":"TeraBox",
                "description":"Use your own cloud storage", "onboarding":"device_code",
                "connectAvailable":terabox is not None, "disconnectAvailable":True,
                "publicUploadAvailable":False})
        elif path == B2_CONNECT:
            if b2_store is None:
                return respond("503 Service Unavailable", "storage_unavailable", "Backblaze setup unavailable")
            payload = connect_backblaze(b2_store, owner, api._read_json(environ))
        elif service is None:
            return respond("503 Service Unavailable", "storage_unavailable", "Cloud storage setup unavailable")
        elif path == PREFLIGHT:
            data = api._read_json(environ)
            if set(data) != {"connectionId"} or not isinstance(data["connectionId"], str):
                raise CloudConsentError("invalid connection request")
            payload = service.preflight(owner, data["connectionId"])
        else:
            if api._read_json(environ) != {}:
                raise CloudConsentError("unexpected request fields")
            payload = service.start(owner)
        return api._response(start_response, "200 OK", payload)
    except PermissionError:
        return respond("401 Unauthorized", "unauthorized", "Sign-in required")
    except B2ConnectionError as error:
        # The exception carries only our fixed reason code and safe explanation,
        # never provider tokens or arbitrary error response content.
        return respond("400 Bad Request", error.code, error.title)
    except CloudConsentError:
        if path == CALLBACK:
            return _completion(start_response, False)
        return respond("400 Bad Request", "cloud_connection_failed", "Cloud connection could not be completed")
    except Exception:
        # Avoid logging raw callback URLs, credentials or provider responses.
        if path == CALLBACK:
            return _completion(start_response, False)
        return respond("503 Service Unavailable", "storage_unavailable", "Cloud storage setup unavailable")
