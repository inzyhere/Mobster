"""Isolated FCM transport for native Mobster accounts.

No Firebase Auth, automatic sends, database writes or client-facing credentials.
The dispatcher must authorize every delivery before invoking this adapter.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import re
import json
import os
import uuid


@dataclass(frozen=True)
class SendResult:
    status: str
    retry_after_seconds: int = 0


def _retry_after(value):
    try:
        return max(0, int(value))
    except (ValueError, TypeError):
        try:
            stamp = parsedate_to_datetime(value)
            return max(0, int((stamp - datetime.now(timezone.utc)).total_seconds()))
        except (ValueError, TypeError, OverflowError):
            return 0


def _uuid(value):
    return str(uuid.UUID(str(value)))


class FcmTransport:
    """HTTP v1 transport, injectable authorized session; no implicit retries."""
    def __init__(self, project_id, session):
        if not isinstance(project_id, str) or not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project_id):
            raise ValueError("invalid FCM project")
        self._url = f"https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"
        self._session = session

    @classmethod
    def from_adc(cls, project_id):
        import google.auth
        from google.auth.transport.requests import AuthorizedSession
        scopes = ["https://www.googleapis.com/auth/firebase.messaging"]
        raw = os.environ.get("MOBSTER_FCM_SERVICE_ACCOUNT_JSON")
        if raw is not None:
            # Some managed hosts expose secret environment variables but not a
            # secret-file API. Never write the key to disk or accept another
            # project's credential. The default ADC path remains supported.
            from google.oauth2 import service_account
            try:
                if len(raw) > 16384:
                    raise ValueError("credential too large")
                info = json.loads(raw)
                if (not isinstance(info, dict) or info.get("type") != "service_account"
                        or info.get("project_id") != project_id
                        or info.get("token_uri") != "https://oauth2.googleapis.com/token"
                        or info.get("universe_domain", "googleapis.com") != "googleapis.com"
                        or not isinstance(info.get("client_email"), str)
                        or not info["client_email"].endswith("@" + project_id + ".iam.gserviceaccount.com")):
                    raise ValueError("credential does not match FCM project")
                credentials = service_account.Credentials.from_service_account_info(info, scopes=scopes)
            except Exception:
                raise ValueError("Invalid configured FCM service credential") from None
        else:
            credentials, _ = google.auth.default(scopes=scopes)
        return cls(project_id, AuthorizedSession(credentials))

    def send(self, token, notification_id, binding_id):
        return self._send(token,notification_id,binding_id,"mobster.native.activity.v1")

    def send_moderation(self,token,notice_id,binding_id):
        return self._send(token,notice_id,binding_id,"mobster.native.moderation.v1")

    def send_status(self,token,event_id,binding_id):
        return self._send(token,event_id,binding_id,"mobster.native.status.v1")

    def _send(self, token, notification_id, binding_id, schema):
        """Return delivery disposition, not receipt confirmation.

        Use opaque identifiers only. Future native receiver must validate its
        current installation binding before displaying a local notification.
        """
        if not isinstance(token, str) or not 1 <= len(token) <= 4096 or not token.isascii() or any(c.isspace() or ord(c)<33 or ord(c)>126 for c in token):
            raise ValueError("invalid registration")
        data = {"schema": schema,
                "notificationId": _uuid(notification_id),
                "bindingId": _uuid(binding_id)}
        payload = {"message": {"token": token, "data": data,
                               "android": {"priority": "HIGH", "ttl": "300s"}}}
        try:
            response = self._session.post(self._url, json=payload,
                                          timeout=(5, 10), allow_redirects=False)
        except Exception:
            # Do not propagate request/credential exceptions or token-bearing URLs.
            return SendResult("retry", 60)
        code = response.status_code
        if 200 <= code < 300:
            return SendResult("accepted")
        try:
            error = response.json().get("error", {})
            details = error.get("details", [])
            unregistered = any(isinstance(d, dict) and
                d.get("@type") == "type.googleapis.com/google.firebase.fcm.v1.FcmError"
                and d.get("errorCode") == "UNREGISTERED" for d in details)
        except (ValueError, TypeError, AttributeError):
            unregistered = False
        if code == 404 and unregistered:
            return SendResult("unregistered")
        if code in (408, 429, 500, 502, 503, 504):
            return SendResult("retry", max(60, _retry_after(response.headers.get("Retry-After"))))
        if code in (401, 403, 404):
            return SendResult("configuration_error")
        return SendResult("rejected")
