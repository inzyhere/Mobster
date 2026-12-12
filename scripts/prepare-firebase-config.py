#!/usr/bin/env python3
"""Prepare local Firebase client config without printing keys or executing .env."""
import json
import os
from pathlib import Path
import re
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "app/google-services.json"
TEMPLATE = ROOT / "app/google-services.template.json"
PACKAGE = "com.inzyhere.universalvideoextractor"
NAME = "MOBSTER_FIREBASE_API_KEY"

def read_key():
    if NAME in os.environ:
        return os.environ[NAME].strip()
    env = ROOT / ".env"
    if not env.is_file():
        return ""
    values = []
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith(NAME + "="):
            value = line.split("=", 1)[1].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            values.append(value)
    if len(values) > 1:
        raise SystemExit("Duplicate MOBSTER_FIREBASE_API_KEY in .env.")
    return values[0] if values else ""

def valid_key(value):
    return isinstance(value, str) and re.fullmatch(r"AIza[A-Za-z0-9_-]{35}", value) is not None

def client(data):
    matches = [c for c in data["client"] if
               c["client_info"]["android_client_info"]["package_name"] == PACKAGE]
    if len(matches) != 1:
        raise SystemExit("Firebase configuration must contain exactly one matching Android client.")
    return matches[0]

def main():
    key = read_key()
    if not key:
        if not TARGET.is_file():
            raise SystemExit("Set MOBSTER_FIREBASE_API_KEY in .env or supply your own app/google-services.json.")
        data = json.loads(TARGET.read_text(encoding="utf-8"))
        if not any(valid_key(k.get("current_key")) for k in client(data)["api_key"]):
            raise SystemExit("Local Firebase client configuration does not contain a valid API key.")
        print("Existing local Firebase client configuration retained.")
        return
    if not valid_key(key):
        raise SystemExit("MOBSTER_FIREBASE_API_KEY has an invalid format.")
    data = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    entry = client(data)["api_key"]
    if len(entry) != 1 or entry[0]["current_key"] != "__MOBSTER_FIREBASE_API_KEY__":
        raise SystemExit("Unexpected Firebase configuration template.")
    entry[0]["current_key"] = key
    if TARGET.exists():
        existing = json.loads(TARGET.read_text(encoding="utf-8"))
        if existing["project_info"]["project_id"] != data["project_info"]["project_id"]:
            raise SystemExit("Refusing to overwrite a different Firebase project configuration.")
        if existing == data:
            print("Local Firebase client configuration already prepared.")
            return
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=TARGET.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            json.dump(data, out, indent=2)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
            os.chmod(temp, 0o600)
            os.replace(temp, TARGET)
        finally:
            temp.unlink(missing_ok=True)
    print("Local Firebase client configuration prepared.")

if __name__ == "__main__":
    main()
