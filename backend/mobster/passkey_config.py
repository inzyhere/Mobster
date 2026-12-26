"""Explicit deployment trust settings shared by WebAuthn and asset links."""
import base64
import json
import re

from .passkey_service import PasskeyAuthService

_FINGERPRINT = re.compile(r"(?:[0-9A-F]{2}:){31}[0-9A-F]{2}")
_ANDROID_PACKAGES = (
    ("com.inzyhere.universalvideoextractor", "MOBSTER_ANDROID_CERT_SHA256"),
    ("online.mobster", "MOBSTER_ANDROID_ONLINE_CERT_SHA256"),
)


def android_fingerprints(raw):
    """Return canonical, unique fingerprints; reject partially invalid lists."""
    if not raw.strip():
        return ()
    values = tuple(dict.fromkeys(item.strip().upper() for item in raw.split(",")))
    if not all(_FINGERPRINT.fullmatch(value) for value in values):
        raise ValueError("Android signing certificate settings must contain SHA-256 fingerprints")
    return values


def android_origin(fingerprint):
    digest = bytes.fromhex(fingerprint.replace(":", ""))
    return "android:apk-key-hash:" + base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def android_associations(environ):
    """Keep separate package/certificate pairings for legacy and current APKs."""
    return tuple((package, android_fingerprints(environ.get(setting, "")))
                 for package, setting in _ANDROID_PACKAGES)


def configured_passkey_service(environ):
    rp_id = environ.get("MOBSTER_WEBAUTHN_RP_ID", "").strip()
    rp_name = environ.get("MOBSTER_WEBAUTHN_RP_NAME", "").strip()
    raw = environ.get("MOBSTER_WEBAUTHN_ORIGINS", "").strip()
    related_raw = environ.get("MOBSTER_WEBAUTHN_RELATED_ORIGINS", "").strip()
    fingerprints = tuple(dict.fromkeys(value for _, values in android_associations(environ) for value in values))
    if not any((rp_id, rp_name, raw, related_raw, fingerprints)):
        return None
    if not rp_id or not rp_name:
        raise ValueError("Configure the WebAuthn RP ID and name together")
    origins = []
    if raw:
        try:
            origins = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("MOBSTER_WEBAUTHN_ORIGINS must be a JSON array") from exc
        if not isinstance(origins, list) or not all(isinstance(item, str) for item in origins):
            raise ValueError("MOBSTER_WEBAUTHN_ORIGINS must be an array of strings")
    # The same explicitly configured signing certificates authorize the Android
    # WebAuthn origins and the public Digital Asset Links association.
    if any(not origin.startswith("https://") for origin in origins):
        raise ValueError("MOBSTER_WEBAUTHN_ORIGINS accepts only HTTPS web origins; configure Android signing fingerprints separately")
    origins.extend(android_origin(value) for value in fingerprints)
    related = []
    if related_raw:
        try:
            related = json.loads(related_raw)
        except json.JSONDecodeError as exc:
            raise ValueError("MOBSTER_WEBAUTHN_RELATED_ORIGINS must be a JSON array") from exc
        if not isinstance(related, list):
            raise ValueError("MOBSTER_WEBAUTHN_RELATED_ORIGINS must be a JSON array")
    return PasskeyAuthService(rp_id=rp_id, rp_name=rp_name, expected_origins=origins,
                              related_origins=related)


def related_origins_payload(service):
    """Publish exactly the opt-in origins also accepted by assertion verification."""
    if service is None or not service.related_origins:
        return None
    return {"origins": list(service.related_origins)}



def assetlinks_payload(environ):
    statements = [
        {"relation": ["delegate_permission/common.handle_all_urls",
                      "delegate_permission/common.get_login_creds"],
         "target": {"namespace": "android_app", "package_name": package,
                    "sha256_cert_fingerprints": list(fingerprints)}}
        for package, fingerprints in android_associations(environ) if fingerprints
    ]
    return statements or None
