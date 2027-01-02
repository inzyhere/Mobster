#!/usr/bin/env python3
"""Verify a signed APK's actual package/certificates against its HTTPS passkey RP."""
import argparse
import json
import re
import ssl
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

RELATION = "delegate_permission/common.get_login_creds"
REQUIRED_RELATIONS = {RELATION, "delegate_permission/common.handle_all_urls"}
FP = re.compile(r"[0-9A-F]{64}")
HOST = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(?:\.(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?))+")


def normalized(value):
    compact = str(value).replace(":", "").upper()
    if not FP.fullmatch(compact):
        raise ValueError("Invalid SHA-256 certificate fingerprint")
    return ":".join(compact[i:i + 2] for i in range(0, 64, 2))


def signer_fingerprints(output):
    lines = re.findall(r"^(?:Signer #\d+|V[1-4](?:\.\d+)? Signer(?: #\d+)?):? certificate SHA-256 digest:\s*([0-9A-Fa-f:]+)\s*$", output, re.M)
    if not lines:
        raise ValueError("APK signer certificate SHA-256 was not found")
    return {normalized(value) for value in lines}


def package_name(output):
    match = re.search(r"^package: name='([^']+)'", output, re.M)
    if not match:
        raise ValueError("APK application ID was not found")
    return match.group(1)


def association_matches(payload, package, signers):
    """Require all actual signers and both required passkey association relations for this package."""
    if not isinstance(payload, list) or not signers:
        return False
    for entry in payload:
        if not isinstance(entry, dict) or not isinstance(entry.get("relation"), list) or not all(relation in entry["relation"] for relation in REQUIRED_RELATIONS):
            continue
        target = entry.get("target")
        if not isinstance(target, dict) or target.get("namespace") != "android_app" or target.get("package_name") != package:
            continue
        fingerprints = target.get("sha256_cert_fingerprints")
        if not isinstance(fingerprints, list):
            continue
        try:
            trusted = {normalized(value) for value in fingerprints}
        except ValueError:
            continue
        if signers <= trusted:
            return True
    return False


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_association(rp):
    if not HOST.fullmatch(rp):
        raise ValueError("Invalid passkey RP DNS hostname")
    url = f"https://{rp}/.well-known/assetlinks.json"
    opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    with opener.open(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=30) as response:
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            raise ValueError("Association must be direct HTTPS 200 application/json")
        body = response.read(65537)
        if len(body) > 65536:
            raise ValueError("Association document exceeds size limit")
        return json.loads(body)


def compiled_config(path):
    source = Path(path).read_text(encoding="utf-8")
    def get(field):
        match = re.search(rf'\b{field}\s*=\s*"([^"]*)";', source)
        if not match:
            raise ValueError(f"Missing compiled {field}")
        return match.group(1)
    return get("MOBSTER_ACCOUNT_API_URL"), get("MOBSTER_PASSKEY_RP_ID")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", required=True)
    parser.add_argument("--apksigner", required=True)
    parser.add_argument("--aapt2", required=True)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("--rp-id")
    options.add_argument("--build-config", help="Compiled BuildConfig.java; guest-only builds may explicitly skip")
    args = parser.parse_args()
    try:
        if args.build_config:
            account_url, rp = compiled_config(args.build_config)
            if not account_url and not rp:
                print("Guest-only build: no account API or passkey RP configured.")
                return 0
            if not account_url or not rp:
                raise ValueError("Account-enabled build requires both API and passkey RP")
        else:
            rp = args.rp_id
        certs = subprocess.check_output([args.apksigner, "verify", "--print-certs", args.apk], text=True)
        signers = signer_fingerprints(certs)
        package = package_name(subprocess.check_output([args.aapt2, "dump", "badging", args.apk], text=True))
        print(f"APK application ID: {package}\nPasskey RP: {rp}")
        for fingerprint in sorted(signers):
            print(f"APK signer SHA-256: {fingerprint}")
        if not association_matches(fetch_association(rp), package, signers):
            raise ValueError("Actual signed APK not authorized by this RP. Use the existing trusted signing key "
                             "or have the owner verify and configure this exact signing identity. Never bypass the association.")
        print("APK package and signing certificates matched the live RP credential association.")
        return 0
    except (ValueError, OSError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"Passkey readiness FAILED: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
