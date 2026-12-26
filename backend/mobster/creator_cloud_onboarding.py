"""Creator storage onboarding policy and Cloudflare OAuth protocol foundation.

Not an upload adapter. Neither provider is enabled for public delivery by this
module. OAuth state must be persisted and consumed atomically by the caller
before exchanging an authorization code.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

import requests

CF_AUTHORIZE = "https://dash.cloudflare.com/oauth2/auth"
CF_TOKEN = "https://dash.cloudflare.com/oauth2/token"


def storage_options(*, cloudflare_ready=False, backblaze_ready=False):
    """Expose only onboarding readiness; never claim a connected account."""
    return [
        {"id": "backblaze_b2", "name": "Backblaze B2",
         "description": "10 GB included storage",
         "onboarding": "guided_scoped_key", "connectAvailable": backblaze_ready is True,
         "disconnectAvailable": True, "publicUploadAvailable": False},
        {"id": "cloudflare_r2", "name": "Cloudflare R2",
         "description": "10 GB-month included storage",
         "onboarding": "oauth", "connectAvailable": cloudflare_ready is True,
         "disconnectAvailable": True, "publicUploadAvailable": False},
    ]


class CloudConsentError(ValueError):
    pass


def _owner(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise CloudConsentError("invalid creator account") from None


@dataclass(frozen=True)
class CloudflareConsent:
    owner_account_id: str
    state: str = field(repr=False)
    verifier: str = field(repr=False)
    authorization_url: str = field(repr=False)


def begin_cloudflare_consent(owner_account_id, *, client_id, redirect_uri, scopes):
    """Server configuration only. Persist state, owner and verifier with TTL.

    Scope IDs must come from the registered OAuth client, not the Android app.
    No subscription or bucket is created by starting consent.
    """
    owner = _owner(owner_account_id)
    if not isinstance(client_id, str) or not client_id.strip():
        raise CloudConsentError("cloud connection is not configured")
    if not isinstance(redirect_uri, str):
        raise CloudConsentError("invalid callback")
    try:
        callback = urlsplit(redirect_uri)
    except ValueError:
        raise CloudConsentError("invalid callback") from None
    if (callback.scheme != "https" or not callback.hostname or callback.username
            or callback.password or callback.fragment or callback.query):
        raise CloudConsentError("invalid callback")
    if (not isinstance(scopes, (list, tuple)) or not scopes
            or any(not isinstance(s, str) or not s or any(c.isspace() for c in s)
                   for s in scopes)):
        raise CloudConsentError("registered scopes are required")
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
    url = CF_AUTHORIZE + "?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri,
        "response_type": "code", "scope": " ".join(dict.fromkeys(scopes)),
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    })
    return CloudflareConsent(owner, state, verifier, url)


def exchange_cloudflare_code(*, client_id, client_secret, redirect_uri, code,
                             verifier, http_post=requests.post):
    """For a server-side client registered with client_secret_basic.

    Caller must first consume the persisted, unexpired, owner-bound attempt.
    Token response is for encrypted server storage only, never an API response.
    """
    if any(not isinstance(v, str) or not v.strip()
           for v in (client_id, client_secret, redirect_uri, code, verifier)):
        raise CloudConsentError("incomplete cloud authorization")
    try:
        response = http_post(CF_TOKEN, auth=(client_id, client_secret),
            data={"grant_type": "authorization_code", "code": code,
                  "redirect_uri": redirect_uri, "code_verifier": verifier},
            timeout=(5, 15), allow_redirects=False)
        if response.status_code != 200:
            raise CloudConsentError("cloud authorization failed")
        payload = response.json()
        if not isinstance(payload, dict):
            raise CloudConsentError("invalid cloud authorization response")
        access = payload.get("access_token")
        refresh = payload.get("refresh_token")
        expires = payload.get("expires_in")
        if (not isinstance(access, str) or not access
                or not isinstance(refresh, str) or not refresh
                or type(expires) is not int or expires <= 0
                or str(payload.get("token_type", "")).lower() != "bearer"):
            raise CloudConsentError("cloud authorization incomplete")
        return {"access_token": access, "refresh_token": refresh, "expires_in": expires}
    except CloudConsentError:
        raise
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        raise CloudConsentError("cloud authorization unavailable") from None


def effective_upload_limit(*, available_bytes, reserved_bytes, file_limit,
                           processing_limit, platform_limit, delivery_verified,
                           spending_control_verified):
    """Public upload preflight from trusted observations; unknown means zero.

    Transactional reservation and revalidation are required separately.
    """
    if delivery_verified is not True or spending_control_verified is not True:
        return 0
    values = (available_bytes, reserved_bytes, file_limit, processing_limit, platform_limit)
    if any(type(v) is not int or not 0 <= v <= 2**63 - 1 for v in values):
        return 0
    return min(max(0, available_bytes - reserved_bytes), file_limit,
               processing_limit, platform_limit)

class CloudReauthorizationRequired(CloudConsentError):
    """Provider explicitly rejected the refresh grant."""


def refresh_cloudflare_credentials(*, client_id, client_secret, refresh_token,
                                   http_post=requests.post):
    """Rotate tokens server-side. Do not retry ambiguous network failures."""
    if any(not isinstance(v, str) or not v.strip()
           for v in (client_id, client_secret, refresh_token)):
        raise CloudReauthorizationRequired("cloud authorization expired")
    try:
        response = http_post(CF_TOKEN, auth=(client_id, client_secret),
            data={"grant_type": "refresh_token", "refresh_token": refresh_token},
            timeout=(5, 15), allow_redirects=False)
        if response.status_code == 400:
            payload = response.json()
            if isinstance(payload, dict) and payload.get("error") == "invalid_grant":
                raise CloudReauthorizationRequired("cloud authorization expired")
        if response.status_code != 200:
            raise CloudConsentError("cloud refresh unavailable")
        payload = response.json()
        if not isinstance(payload, dict):
            raise CloudConsentError("cloud refresh unavailable")
        access, refresh, expires = (payload.get("access_token"),
            payload.get("refresh_token", refresh_token), payload.get("expires_in"))
        if (not isinstance(access, str) or not access
                or not isinstance(refresh, str) or not refresh
                or type(expires) is not int or expires <= 0
                or str(payload.get("token_type", "")).lower() != "bearer"):
            raise CloudConsentError("cloud refresh unavailable")
        return {"access_token": access, "refresh_token": refresh, "expires_in": expires}
    except CloudConsentError:
        raise
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        raise CloudConsentError("cloud refresh unavailable") from None
