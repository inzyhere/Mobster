"""Small, dependency-free HTTP range retry policy shared by Mobster downloads."""

RETRYABLE_RANGE_HTTP_STATUSES = frozenset({408, 425, 429})


def is_retryable_range_status(status_code):
    """Return True for temporary HTTP failures where verified partial bytes remain useful."""
    try:
        status = int(status_code)
    except (TypeError, ValueError):
        return False
    return status in RETRYABLE_RANGE_HTTP_STATUSES or 500 <= status <= 599
