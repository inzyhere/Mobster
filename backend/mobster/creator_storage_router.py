"""Resolve the exact Backblaze connection used by a multipart session.

No platform storage fallback. Provider credentials are read only from the
encrypted connection store. The factory rechecks provider authorization and bucket privacy before use.
R2 is deliberately unavailable until scoped S3 provisioning and cost controls
are verified.
"""
from __future__ import annotations

import re

import boto3
from botocore.config import Config

from .creator_cloud_onboarding import CloudConsentError, _owner
from .creator_b2_onboarding import creator_prefix, authorize_b2
from .creator_multipart import CreatorMultipartTransfer

_ENDPOINT = re.compile(r"https://s3\.([a-z0-9-]+)\.backblazeb2\.com")


def resolve_creator_transfer(store, owner, connection_id, *, expected_provider,
                             expected_subject, expected_bucket, expected_bucket_id, client_factory=boto3.client,
                             authorize=authorize_b2):
    """Only a trusted persisted session may supply the expected identity.

    Reconnecting the same provider account with a different bucket does not
    silently redirect an existing transfer. Billing/capacity verification and
    reservation are independent prerequisites to calling any write method.
    """
    owner, connection_id = _owner(owner), _owner(connection_id)
    provider, subject, credentials = store.read_authorization(owner, connection_id)
    if (provider != expected_provider or provider != "backblaze_b2"
            or subject != expected_subject or not isinstance(credentials, dict)
            or credentials.get("bucket_name") != expected_bucket
            or credentials.get("bucket_id") != expected_bucket_id
            or credentials.get("prefix") != creator_prefix(owner)):
        raise CloudConsentError("original storage connection unavailable")
    endpoint = credentials.get("s3_endpoint")
    match = _ENDPOINT.fullmatch(endpoint) if isinstance(endpoint, str) else None
    if match is None or match.group(1) != credentials.get("region"):
        raise CloudConsentError("storage endpoint unavailable")
    key_id, secret = credentials.get("key_id"), credentials.get("application_key")
    if (not isinstance(key_id, str) or not re.fullmatch(r"[A-Za-z0-9]{1,128}", key_id)
            or not isinstance(secret, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,512}", secret)):
        raise CloudConsentError("storage credentials unavailable")
    # The owner can alter bucket visibility or revoke/replace keys after linking.
    # Never issue a new grant from the saved credential snapshot alone.
    observed = authorize(owner, key_id=key_id, application_key=secret)
    if (observed.account_id, observed.bucket_id, observed.bucket_name,
            observed.prefix, observed.s3_endpoint, observed.region) != (
            subject, expected_bucket_id, expected_bucket, creator_prefix(owner),
            endpoint, match.group(1)):
        raise CloudConsentError("original private storage identity no longer verified")
    client = client_factory("s3", endpoint_url=endpoint, region_name=match.group(1),
        aws_access_key_id=key_id, aws_secret_access_key=secret,
        config=Config(signature_version="s3v4", s3={"addressing_style":"path"},
                      connect_timeout=5, read_timeout=30,
                      retries={"total_max_attempts":1},
                      request_checksum_calculation="when_required",
                      response_checksum_validation="when_required"))
    return CreatorMultipartTransfer(client, owner=owner, connection_id=connection_id,
        provider=provider, bucket=expected_bucket)
