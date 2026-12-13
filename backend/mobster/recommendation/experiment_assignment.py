"""Server-side experiment assignment primitive, deliberately not activated.

Call only for separately eligible, consenting subjects. No identifier or
assignment is persisted or logged here. A stable secret and experiment version
are required for consistent assignments across instances.
"""
import hashlib
import hmac
import json

BUCKETS = 10_000


def assign(subject, experiment, *, secret, enabled=False, eligible=False,
           treatment_buckets=500):
    if not enabled or not eligible:
        return None
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise ValueError("experiment secret must contain at least 32 bytes")
    if not isinstance(subject, str) or not subject or len(subject) > 256:
        raise ValueError("stable subject required")
    if not isinstance(experiment, str) or not experiment or len(experiment) > 100:
        raise ValueError("versioned experiment ID required")
    if type(treatment_buckets) is not int or not 0 <= treatment_buckets <= BUCKETS:
        raise ValueError("invalid treatment allocation")
    message = json.dumps(["mobster-experiment-v1", experiment, subject],
                         ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    digest = hmac.new(secret, message, hashlib.sha256).digest()
    bucket = int.from_bytes(digest[:8], "big") * BUCKETS // (1 << 64)
    return "challenger" if bucket < treatment_buckets else "baseline"
