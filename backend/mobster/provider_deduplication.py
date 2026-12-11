"""Bounded, stateless deduplication for external provider page chains.

A signed cursor carries keyed 96-bit fingerprints, not raw URLs or IDs.
No shared cache, database write, upstream replay or extra request is required.
"""
import base64
import hashlib
import hmac
import struct
import time

from .feed_continuation import InvalidContinuation, ProviderContinuation

MAX_FINGERPRINTS = 400
MAX_CURSOR_LENGTH = 6600
_WIDTH = 12
_HEADER = struct.Struct("!BHQ32s")
_DOMAIN = b"mobster-provider-dedup-v2\0"


class DeduplicatingContinuation(ProviderContinuation):
    def _sign(self, payload):
        return hmac.new(self.secret, _DOMAIN + payload, hashlib.sha256).digest()

    def fingerprint(self, kind, value):
        return hmac.new(self.secret, _DOMAIN + b"key\0" + kind.encode("ascii")
                        + b"\0" + value.encode("utf-8"), hashlib.sha256).digest()[:_WIDTH]

    def issue_page(self, scope, position, seen, *, ttl=1800):
        if (type(position) is not int or not 1 <= position <= 10
                or not 60 <= ttl <= 3600 or len(seen) > MAX_FINGERPRINTS
                or any(not isinstance(x, bytes) or len(x) != _WIDTH for x in seen)):
            raise ValueError("invalid provider continuation state")
        payload = _HEADER.pack(2, position, int(self.clock()) + ttl, bytes.fromhex(scope))
        payload += b"".join(sorted(set(seen)))
        token = base64.urlsafe_b64encode(payload + self._sign(payload)).decode("ascii").rstrip("=")
        if len(token) > MAX_CURSOR_LENGTH:
            raise ValueError("provider continuation exceeds limit")
        return token

    def resolve_page(self, token, scope):
        try:
            if not isinstance(token, str) or not 1 <= len(token) <= MAX_CURSOR_LENGTH:
                raise ValueError("invalid cursor length")
            raw = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True)
            if base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=") != token:
                raise ValueError("noncanonical cursor")
            payload, signature = raw[:-32], raw[-32:]
            if not hmac.compare_digest(signature, self._sign(payload)):
                raise ValueError("invalid signature")
            version, position, expiry, bound_scope = _HEADER.unpack_from(payload)
            keys = payload[_HEADER.size:]
            if (version != 2 or not 1 <= position <= 10 or expiry <= int(self.clock())
                    or bound_scope != bytes.fromhex(scope) or len(keys) % _WIDTH
                    or len(keys) > MAX_FINGERPRINTS * _WIDTH):
                raise ValueError("invalid cursor state")
            seen = {keys[i:i + _WIDTH] for i in range(0, len(keys), _WIDTH)}
            if len(seen) * _WIDTH != len(keys):
                raise ValueError("duplicate cursor keys")
            return position, seen
        except (ValueError, TypeError, UnicodeError, struct.error) as exc:
            raise InvalidContinuation("invalid or expired provider continuation; refresh feed") from exc

    def accept(self, seen, identity, source):
        keys = {self.fingerprint("id", identity), self.fingerprint("url", source)}
        if seen.intersection(keys):
            return False
        if len(seen | keys) > MAX_FINGERPRINTS:
            raise ValueError("provider deduplication capacity exceeded")
        seen.update(keys)
        return True
