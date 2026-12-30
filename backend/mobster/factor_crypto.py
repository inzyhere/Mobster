"""Offline-tested TOTP cryptographic primitives; not an authentication endpoint.

Callers must enforce an independently verified primary proof, bounded attempts,
and atomically persist the advancing counter before granting any credential.
Secret material is never returned by this module except for explicit enrollment
and the authenticated storage-decoding path. Never log or serialize it.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import uuid
from dataclasses import dataclass
from urllib.parse import quote, urlencode

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PERIOD = 30
DIGITS = 6
SEED_BYTES = 20
VALID_PURPOSES = frozenset({"consumer", "operator"})


def new_seed() -> bytes:
    return secrets.token_bytes(SEED_BYTES)


def _seed(seed: bytes) -> bytes:
    if not isinstance(seed, bytes) or len(seed) != SEED_BYTES:
        raise ValueError("invalid authenticator material")
    return seed


def provisioning_uri(seed: bytes, account_label: str, purpose: str) -> str:
    """One-time enrollment payload; render QR locally, never transmit to a QR service."""
    if (purpose not in VALID_PURPOSES or not isinstance(account_label, str)
            or not 1 <= len(account_label) <= 64
            or ":" in account_label or any(ord(c) < 32 or ord(c) == 127 for c in account_label)):
        raise ValueError("invalid authenticator label")
    issuer = "Mobster Admin" if purpose == "operator" else "Mobster"
    encoded = base64.b32encode(_seed(seed)).decode("ascii").rstrip("=")
    return "otpauth://totp/" + quote(issuer + ":" + account_label, safe="") + "?" + urlencode({
        "secret": encoded, "issuer": issuer, "algorithm": "SHA1", "digits": DIGITS, "period": PERIOD,
    })


def _hotp(seed: bytes, step: int, digits: int = DIGITS) -> str:
    if isinstance(step, bool) or not isinstance(step, int) or not 0 <= step < 2**64:
        raise ValueError("invalid authenticator step")
    if digits not in (6, 8):
        raise ValueError("invalid authenticator digits")
    digest = hmac.digest(_seed(seed), struct.pack(">Q", step), "sha1")
    offset = digest[-1] & 15
    value = int.from_bytes(digest[offset:offset + 4], "big") & 0x7FFFFFFF
    return str(value % (10 ** digits)).zfill(digits)


def matching_unused_step(seed: bytes, code: str, *, unix_seconds: int, last_step: int) -> int | None:
    """Return an advancing matching counter within +/- one step, else None.

    Check all eligible candidates without early return. The database caller must
    lock the enrolled factor and persist the returned counter in the same
    transaction as proof consumption, before creating a normal session.
    """
    _seed(seed)
    if (not isinstance(code, str) or len(code) != DIGITS
            or not code.isascii() or not code.isdecimal()):
        return None
    if (isinstance(unix_seconds, bool) or not isinstance(unix_seconds, int)
            or unix_seconds < 0 or unix_seconds // PERIOD >= 2**64 - 1
            or isinstance(last_step, bool) or not isinstance(last_step, int)
            or last_step < -1):
        raise ValueError("invalid authenticator clock or state")
    current = unix_seconds // PERIOD
    matches = []
    for step in range(max(0, current - 1), current + 2):
        matched = hmac.compare_digest(_hotp(seed, step), code)
        if matched and step > last_step:
            matches.append(step)
    # Prefer the most recent match when the six-digit values happen to collide.
    return max(matches) if matches else None


@dataclass(frozen=True, repr=False)
class SealedSeed:
    key_id: str
    nonce: bytes
    ciphertext: bytes


class FactorKeyring:
    """Versioned AES-256-GCM encryption under external, purpose-bound keys.

    The caller supplies the secret keyring from a secured runtime secret store,
    not from the database or a configuration file committed to source.
    """

    def __init__(self, keys: dict[str, bytes], active_key_id: str):
        if (not isinstance(active_key_id, str) or active_key_id not in keys
                or any(not isinstance(k, str) or not 1 <= len(k) <= 64
                       or not isinstance(v, bytes) or len(v) != 32 for k, v in keys.items())):
            raise ValueError("invalid authenticator key configuration")
        self._keys = dict(keys)
        self._active = active_key_id

    def shares_key_material(self, other: "FactorKeyring") -> bool:
        """Reject accidental cross-audience key reuse without exposing keys."""
        return any(hmac.compare_digest(left,right) for left in self._keys.values() for right in other._keys.values())

    @staticmethod
    def _aad(account_id, factor_id, purpose: str, key_id: str) -> bytes:
        if purpose not in VALID_PURPOSES:
            raise ValueError("invalid authenticator purpose")
        return (b"mobster-factor-v1\0" + uuid.UUID(str(account_id)).bytes
                + uuid.UUID(str(factor_id)).bytes + b"\0" + purpose.encode("ascii")
                + b"\0" + key_id.encode("utf-8"))

    def seal(self, seed: bytes, *, account_id, factor_id, purpose: str) -> SealedSeed:
        key_id = self._active
        nonce = secrets.token_bytes(12)
        encrypted = AESGCM(self._keys[key_id]).encrypt(
            nonce, _seed(seed), self._aad(account_id, factor_id, purpose, key_id))
        return SealedSeed(key_id, nonce, encrypted)

    def open(self, value: SealedSeed, *, account_id, factor_id, purpose: str) -> bytes:
        key = self._keys.get(value.key_id)
        if key is None:
            raise ValueError("authenticator key unavailable")
        if len(value.nonce) != 12 or len(value.ciphertext) != SEED_BYTES + 16:
            raise ValueError("invalid authenticator ciphertext")
        return _seed(AESGCM(key).decrypt(
            value.nonce, value.ciphertext, self._aad(account_id, factor_id, purpose, value.key_id)))


def new_recovery_code() -> str:
    """128-bit code; one-time display, then store only the salted digest."""
    return secrets.token_hex(16)


def recovery_digest(code: str, salt: bytes) -> bytes:
    if (not isinstance(code, str) or len(code) != 32 or not code.isascii()
            or any(c not in "0123456789abcdef" for c in code)
            or not isinstance(salt, bytes) or len(salt) != 16):
        raise ValueError("invalid recovery material")
    return hashlib.sha256(b"mobster-recovery-v1\0" + salt + code.encode("ascii")).digest()


def recovery_matches(code: str, salt: bytes, digest: bytes) -> bool:
    try:
        return hmac.compare_digest(recovery_digest(code, salt), digest)
    except (TypeError, ValueError):
        return False
