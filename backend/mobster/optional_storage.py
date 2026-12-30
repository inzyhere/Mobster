"""Optional storage boundary for the HTTP API; workers remain strict."""
import logging

from botocore.exceptions import BotoCoreError

from .neon_object_storage import NeonObjectStorage


def optional_upload_storage():
    """Keep unrelated API features available when storage cannot be configured.

    The upload and delivery routes already fail closed without an adapter.
    Do not relax the provider's strict configuration checks for upload workers.
    """
    try:
        return NeonObjectStorage.from_environment()
    except (RuntimeError, ValueError, BotoCoreError):
        logging.getLogger(__name__).error(
            "Object storage initialization failed; uploads and private media delivery "
            "are disabled until storage configuration is corrected and the API restarts."
        )
        return None


def optional_operator_review_storage():
    from .operator_media import configured
    if not configured():
        return None
    try:
        return NeonObjectStorage.from_environment(review_only=True)
    except (RuntimeError, ValueError, BotoCoreError):
        logging.getLogger(__name__).warning("Operator media review storage is unavailable")
        return None
