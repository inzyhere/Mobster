"""Independent operator proof encoding; no enrollment, login or token issuance.

A trusted verifier must consume the server's short-lived random challenge in a
transaction, revalidate the immutable authority, and verify this device proof
in addition to operator WebAuthn and TOTP where required. Client-supplied role,
username, session IDs or public keys are never authority.
"""
from __future__ import annotations

import hashlib
import re
import struct
import uuid

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

_DOMAIN = b'Mobster operator proof v1\x00'
_CONTEXT = b'Mobster operator request v1\x00'
_TOKEN = re.compile(r'[A-Za-z0-9_-]{43}', re.ASCII)
_METHODS = frozenset({'GET','POST','PUT','PATCH','DELETE'})
_KINDS = frozenset({'login','request','refresh','step_up'})


def _frame(parts: tuple[bytes, ...]) -> bytes:
    return b''.join(struct.pack('>I', len(part)) + part for part in parts)


def token_digest(token: str) -> bytes:
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise ValueError('invalid operator challenge or token')
    return hashlib.sha256(token.encode('ascii')).digest()


def request_context(method: str, raw_target: bytes, exact_body: bytes) -> bytes:
    """Bind the exact trusted HTTP request bytes, never decoded/rerouted text."""
    if method not in _METHODS:
        raise ValueError('invalid operator method')
    if (not isinstance(raw_target, bytes) or not raw_target.startswith(b'/')
            or len(raw_target) > 8192 or any(v < 33 or v > 126 for v in raw_target)
            or b'#' in raw_target or b'\\' in raw_target or raw_target.startswith(b'//')):
        raise ValueError('invalid operator target')
    if not isinstance(exact_body, bytes):
        raise ValueError('invalid operator body')
    return hashlib.sha256(_CONTEXT + _frame((method.encode('ascii'), raw_target,
                                            hashlib.sha256(exact_body).digest()))).digest()


def proof_message(*, account_id: uuid.UUID, generation: int, device_id: uuid.UUID,
                  kind: str, challenge: str, context_sha256: bytes,
                  session_id: uuid.UUID | None = None) -> bytes:
    if kind not in _KINDS or (session_id is None) != (kind == 'login'):
        raise ValueError('invalid operator purpose')
    if type(generation) is not int or not 1 <= generation <= 2**63 - 1:
        raise ValueError('invalid authority generation')
    if not isinstance(account_id, uuid.UUID) or not isinstance(device_id, uuid.UUID):
        raise ValueError('invalid authority identifier')
    if session_id is not None and not isinstance(session_id, uuid.UUID):
        raise ValueError('invalid session identifier')
    if not isinstance(context_sha256, bytes) or len(context_sha256)!=32:
        raise ValueError('invalid request binding')
    return _DOMAIN + _frame((account_id.bytes, struct.pack('>Q', generation),
                             device_id.bytes, kind.encode('ascii'),
                             token_digest(challenge), context_sha256,
                             session_id.bytes if session_id else b''))


def verify_device_proof(public_key_der: bytes, signature_der: bytes, **context) -> bool:
    """P-256 SHA256withECDSA, compatible with Android Keystore. Strict key type.

    DER signatures can have alternative valid encodings; replay protection is
    based on the one-use server challenge, never the signature bytes.
    """
    try:
        if (not isinstance(public_key_der, bytes) or not 64 <= len(public_key_der) <= 256
                or not isinstance(signature_der, bytes) or not 8 <= len(signature_der) <= 72):
            return False
        key = serialization.load_der_public_key(public_key_der)
        if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
            return False
        # Reject trailing or noncanonical key encodings.
        if key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo) != public_key_der:
            return False
        key.verify(signature_der, proof_message(**context), ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, UnsupportedAlgorithm, ValueError, TypeError, OverflowError):
        return False
