"""Stateless, versioned provider continuations. Never accept a caller-selected URL."""
import base64
import hashlib
import hmac
import json
import time


class InvalidContinuation(ValueError):
    pass


class ProviderContinuation:
    def __init__(self, secret, clock=time.time):
        if not isinstance(secret, bytes) or len(secret) < 32:
            raise ValueError("continuation secret too short")
        self.secret = secret
        self.clock = clock

    @staticmethod
    def scope(provider, surface, query, owner):
        return hashlib.sha256(json.dumps([provider, surface, query, owner],
            ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()

    def _signature(self, payload):
        return hmac.new(self.secret, b"mobster-provider-continuation-v1\0" + payload, hashlib.sha256).digest()

    def issue(self, scope, position, *, ttl=1800):
        if type(position) is not int or not 1 <= position <= 10000 or not 60 <= ttl <= 3600:
            raise ValueError("invalid continuation bounds")
        payload = json.dumps({"v": 1, "s": scope, "p": position, "exp": int(self.clock()) + ttl},
                             separators=(",", ":"), sort_keys=True).encode("utf-8")
        return base64.urlsafe_b64encode(payload + self._signature(payload)).decode("ascii").rstrip("=")

    def resolve(self, token, scope):
        try:
            if not isinstance(token, str) or not 1 <= len(token) <= 1024:
                raise ValueError("invalid token length")
            raw = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True)
            if base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=") != token:
                raise ValueError("noncanonical token")
            payload, signature = raw[:-32], raw[-32:]
            if not hmac.compare_digest(signature, self._signature(payload)):
                raise ValueError("invalid signature")
            data = json.loads(payload)
            if (not isinstance(data, dict) or data.get("v") != 1 or data.get("s") != scope
                    or type(data.get("exp")) is not int or data["exp"] <= int(self.clock())
                    or type(data.get("p")) is not int or not 1 <= data["p"] <= 10000):
                raise ValueError("expired or mismatched token")
            return data["p"]
        except (ValueError, TypeError, UnicodeError, KeyError) as exc:
            raise InvalidContinuation("invalid or expired provider continuation") from exc


def ranked_cursor_scope(surface, session_id, account_id, query):
    """Scope native keyset pagination to the actual server-issued feed session."""
    return "ranked-v2:" + ProviderContinuation.scope("native", surface, query or "",
                                                     [str(session_id), account_id])
