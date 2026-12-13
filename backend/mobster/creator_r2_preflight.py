"""Read-only Cloudflare R2 onboarding preflight.

R2 subscriptions and metered operations may incur charges. This module never
activates a subscription, creates a bucket or provisions a token. A successful
probe is not proof of zero-cost operation or permission to publish.
"""
from __future__ import annotations

import hashlib
import re
import time
import uuid

import requests

from .creator_cloud_onboarding import CloudConsentError, _owner

_ACCOUNT = re.compile(r"^[a-f0-9]{32}$")
_API = "https://api.cloudflare.com/client/v4/accounts"


def creator_bucket_name(owner, connection_id):
    """Stable per-connection name, never supplied by an untrusted client."""
    owner, connection_id = _owner(owner), _owner(connection_id)
    return "mobster-" + hashlib.sha256(
        ("mobster-r2-v1:" + owner + ":" + connection_id).encode("ascii")
    ).hexdigest()[:40]


def inspect_r2_access(*, owner, connection_id, provider_subject, credentials,
                      http_get=requests.get, now=None):
    """Probe the dedicated bucket without enumerating or exposing other files."""
    name = creator_bucket_name(owner, connection_id)
    if not isinstance(provider_subject, str) or not _ACCOUNT.fullmatch(provider_subject):
        raise CloudConsentError("cloud account unavailable")
    now = int(time.time()) if now is None else now
    if not isinstance(credentials, dict):
        raise CloudConsentError("cloud authorization unavailable")
    token, expires = credentials.get("access_token"), credentials.get("expires_at")
    base = {"bucketConfigured": False, "publicUploadAvailable": False,
            "availableBytes": None, "effectiveUploadLimitBytes": 0}
    if (not isinstance(token, str) or not token or not token.isascii()
            or any(ord(c) <= 32 or ord(c) >= 127 for c in token)
            or type(expires) is not int or expires <= now + 60):
        return dict(base, state="reauthorization_required")
    endpoint = _API + "/" + provider_subject + "/r2/buckets"
    try:
        headers = {"Authorization": "Bearer " + token}
        # Listing with a name filter is a read-only subscription/permission
        # probe. Do not return any existing bucket names to the Mobster UI.
        response = http_get(endpoint, headers=headers, params={"name_contains": name},
                            timeout=(5, 15), allow_redirects=False)
        if response.status_code in (401, 403):
            return dict(base, state="r2_access_required")
        if response.status_code != 200:
            return dict(base, state="r2_unavailable")
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("success") is not True:
            return dict(base, state="r2_unavailable")
        if not isinstance(payload.get("result"), dict) or not isinstance(payload["result"].get("buckets"), list):
            return dict(base, state="r2_unavailable")
        rows = payload["result"]["buckets"]
        matches = [row for row in rows if isinstance(row, dict) and row.get("name") == name]
        # A matching name alone is not proof Mobster created/owns the bucket.
        # Do not adopt an existing bucket based on its name.
        if matches:
            return dict(base, state="bucket_ownership_unverified")
        return dict(base, state="spending_control_required")
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        return dict(base, state="r2_unavailable")
