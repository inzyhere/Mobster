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
_REQUIRED = {"listBuckets", "listFiles", "readFiles", "writeFiles", "deleteFiles"}
_ALLOWED = _REQUIRED | {"listBuckets", "readBuckets", "readBucketEncryption", "shareFiles"}
_ID = re.compile(r"^[A-Za-z0-9]{1,128}$")
_BUCKET = re.compile(r"^[A-Za-z0-9-]{6,63}$")
_S3 = re.compile(r"https://s3\.([a-z0-9-]+)\.backblazeb2\.com")
_API = re.compile(r"https://api[0-9]+\.backblazeb2\.com")


@dataclass(frozen=True)
class B2Authorization:
    account_id: str
    bucket_id: str
    bucket_name: str
    prefix: str
    s3_endpoint: str
    region: str


def creator_prefix(owner):
    return "mobster/" + _owner(owner) + "/"


def authorize_b2(owner, *, key_id, application_key, http_get=requests.get, http_post=requests.post):
    """Accept only a restricted single-bucket key scoped to this creator.
    No master key, bucket-management permissions or arbitrary endpoints.
    """
    prefix = creator_prefix(owner)
    if (not isinstance(key_id, str) or not _ID.fullmatch(key_id)
            or not isinstance(application_key, str)
            or not 1 <= len(application_key) <= 512
            or not re.fullmatch(r"[A-Za-z0-9_-]+", application_key)):
        raise CloudConsentError("invalid Backblaze application key")
    try:
        response = http_get(AUTHORIZE, auth=(key_id, application_key),
                            timeout=(5, 15), allow_redirects=False)
        if response.status_code != 200:
            raise CloudConsentError("Backblaze authorization unavailable")
        data = response.json()
        account = data["accountId"]
        storage = data["apiInfo"]["storageApi"]
        allowed = storage["allowed"]
        buckets, caps = allowed["buckets"], allowed["capabilities"]
        if (not isinstance(account, str) or not _ID.fullmatch(account)
                or not isinstance(buckets, list) or len(buckets) != 1
                or not isinstance(caps, list) or not all(isinstance(c, str) for c in caps)
                or not _REQUIRED <= set(caps) <= _ALLOWED
                or allowed.get("namePrefix") != prefix):
            raise CloudConsentError("use a single-bucket key restricted to your Mobster folder")
        bucket_id, name = buckets[0]["id"], buckets[0]["name"]
        if (not isinstance(bucket_id, str) or not _ID.fullmatch(bucket_id)
                or not isinstance(name, str) or not _BUCKET.fullmatch(name)):
            raise CloudConsentError("Backblaze bucket unavailable")
        endpoint = storage["s3ApiUrl"]
        match = _S3.fullmatch(endpoint) if isinstance(endpoint, str) else None
        if match is None:
            raise CloudConsentError("Backblaze endpoint unavailable")
        api_url, token = storage["apiUrl"], data["authorizationToken"]
        if (not isinstance(api_url, str) or not _API.fullmatch(api_url)
                or not isinstance(token, str) or not 1 <= len(token) <= 8192
                or any(ord(ch) < 33 or ord(ch) > 126 for ch in token)):
            raise CloudConsentError("Backblaze bucket inspection unavailable")
        inspection = http_post(api_url + "/b2api/v4/b2_list_buckets",
            headers={"Authorization": token},
            json={"accountId": account, "bucketId": bucket_id},
            timeout=(5, 15), allow_redirects=False)
        if inspection.status_code != 200:
            raise CloudConsentError("Backblaze bucket inspection unavailable")
        rows = inspection.json()["buckets"]
        if (not isinstance(rows, list) or len(rows) != 1
                or rows[0]["accountId"] != account or rows[0]["bucketId"] != bucket_id
                or rows[0]["bucketName"] != name or rows[0]["bucketType"] != "allPrivate"):
            raise CloudConsentError("a private Backblaze bucket is required")
        return B2Authorization(account, bucket_id, name, prefix, endpoint, match.group(1))
    except CloudConsentError:
        raise
    except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError, IndexError):
        raise CloudConsentError("Backblaze authorization unavailable") from None


def b2_readiness():
    """Never infer balance, payment status or caps from successful key auth."""
    return {"state": "spending_control_required", "publicUploadAvailable": False,
            "availableBytes": None, "effectiveUploadLimitBytes": 0}
