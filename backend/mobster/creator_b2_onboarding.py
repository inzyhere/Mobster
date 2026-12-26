"""Backblaze B2 scoped-key connection. No billing or write operations.

A valid key does not prove that its account is free-only. Until account-wide
cost controls and immutable delivery are verified, no public transfer is issued.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import requests

from .creator_cloud_onboarding import CloudConsentError, _owner

AUTHORIZE = "https://api.backblazeb2.com/b2api/v4/b2_authorize_account"
# Linking performs only authorization and a single bucket metadata read.
# The standard console's optional listing/metadata capabilities do not grant
# access to other bucket files. Keep bucket/prefix enforced and reject
# account/key management, bucket writes and governance/retention mutations.
_REQUIRED = {"listBuckets", "listFiles", "readFiles"}
_ALLOWED = _REQUIRED | {"writeFiles", "deleteFiles", "shareFiles",
    "listAllBucketNames", "readBuckets", "readBucketEncryption", "readBucketRetentions",
    "readFileLegalHolds", "readFileRetentions", "readBucketReplications",
    "readBucketNotifications", "readBucketLogging"}
_ID = re.compile(r"^[A-Za-z0-9]{1,128}$")
_BUCKET = re.compile(r"^[A-Za-z0-9-]{6,63}$")
_S3 = re.compile(r"https://s3\.([a-z0-9-]+)\.backblazeb2\.com")
_API = re.compile(r"https://api[0-9]+\.backblazeb2\.com")


class B2ConnectionError(CloudConsentError):
    """Fixed, non-secret reason codes safe to return to the authenticated owner."""
    def __init__(self, code, title):
        super().__init__(title)
        self.code = code
        self.title = title


@dataclass(frozen=True)
class B2Authorization:
    account_id: str
    bucket_id: str
    bucket_name: str
    prefix: str
    s3_endpoint: str
    region: str
    capabilities: tuple[str, ...] = ()


def creator_prefix(owner):
    return "mobster/" + _owner(owner) + "/"


def authorize_b2(owner, *, key_id, application_key, require_write=True, http_get=requests.get, http_post=requests.post):
    """Accept only a restricted single-bucket key scoped to this creator.
    No master key, bucket-management permissions or arbitrary endpoints.
    """
    prefix = creator_prefix(owner)
    if (not isinstance(key_id, str) or not _ID.fullmatch(key_id)
            or not isinstance(application_key, str)
            or not 1 <= len(application_key) <= 512
            or not re.fullmatch(r"[A-Za-z0-9_-]+", application_key)):
        raise B2ConnectionError("b2_invalid_key_format", "Check the application key ID and key format.")
    try:
        response = http_get(AUTHORIZE, auth=(key_id, application_key),
                            timeout=(5, 15), allow_redirects=False)
        if response.status_code in (400, 401, 403):
            raise B2ConnectionError("b2_key_rejected", "Backblaze rejected this key. Check the key ID, secret and expiry.")
        if response.status_code != 200:
            raise B2ConnectionError("b2_provider_unavailable", "Backblaze is temporarily unavailable.")
        data = response.json()
        account = data["accountId"]
        storage = data["apiInfo"]["storageApi"]
        allowed = storage["allowed"]
        buckets, caps = allowed["buckets"], allowed["capabilities"]
        if not isinstance(account, str) or not _ID.fullmatch(account):
            raise B2ConnectionError("b2_provider_response", "Backblaze returned an invalid account response.")
        if not isinstance(buckets, list) or len(buckets) != 1:
            raise B2ConnectionError("b2_bucket_scope", "Choose exactly one private bucket, not all buckets or a master key.")
        if allowed.get("namePrefix") != prefix:
            raise B2ConnectionError("b2_prefix_scope", "Set the exact Mobster file name prefix shown in the app.")
        required = _REQUIRED | ({"writeFiles", "deleteFiles"} if require_write else set())
        if (not isinstance(caps, list) or not all(isinstance(c, str) for c in caps)
                or not required <= set(caps) <= _ALLOWED):
            raise B2ConnectionError("b2_key_permissions", "Use a restricted key with the required file permissions and no administration permissions.")
        bucket_id, name = buckets[0]["id"], buckets[0]["name"]
        if (not isinstance(bucket_id, str) or not _ID.fullmatch(bucket_id)
                or not isinstance(name, str) or not _BUCKET.fullmatch(name)):
            raise B2ConnectionError("b2_provider_response", "Backblaze returned invalid bucket metadata.")
        endpoint = storage["s3ApiUrl"]
        match = _S3.fullmatch(endpoint) if isinstance(endpoint, str) else None
        if match is None:
            raise B2ConnectionError("b2_provider_response", "Backblaze returned an unsupported storage endpoint.")
        api_url, token = storage["apiUrl"], data["authorizationToken"]
        if (not isinstance(api_url, str) or not _API.fullmatch(api_url)
                or not isinstance(token, str) or not 1 <= len(token) <= 8192
                or any(ord(ch) < 33 or ord(ch) > 126 for ch in token)):
            raise B2ConnectionError("b2_provider_response", "Backblaze returned invalid bucket inspection metadata.")
        inspection = http_post(api_url + "/b2api/v4/b2_list_buckets",
            headers={"Authorization": token},
            json={"accountId": account, "bucketId": bucket_id},
            timeout=(5, 15), allow_redirects=False)
        if inspection.status_code in (401, 403):
            raise B2ConnectionError("b2_bucket_listing", "Enable Allow List All Bucket Names on the restricted Backblaze key.")
        if inspection.status_code != 200:
            raise B2ConnectionError("b2_provider_unavailable", "Backblaze bucket verification is temporarily unavailable.")
        rows = inspection.json()["buckets"]
        if (not isinstance(rows, list) or len(rows) != 1
                or rows[0]["accountId"] != account or rows[0]["bucketId"] != bucket_id
                or rows[0]["bucketName"] != name or rows[0]["bucketType"] != "allPrivate"):
            raise B2ConnectionError("b2_private_bucket", "Use a private Backblaze bucket matching this key.")
        return B2Authorization(account, bucket_id, name, prefix, endpoint, match.group(1), tuple(sorted(set(caps))))
    except CloudConsentError:
        raise
    except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError, IndexError):
        raise B2ConnectionError("b2_provider_unavailable", "Backblaze authorization could not be verified right now.") from None


def b2_readiness():
    """Never infer balance, payment status or caps from successful key auth."""
    return {"state": "spending_control_required", "publicUploadAvailable": False,
            "availableBytes": None, "effectiveUploadLimitBytes": 0}
