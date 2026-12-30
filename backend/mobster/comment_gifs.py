"""Opt-in reaction GIF sources; retain provider references, never media copies."""
from __future__ import annotations

import json
import os
import re
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .dependency_circuit import CircuitUnavailable, DependencyCircuit

PROVIDERS = {"klipy": "KLIPY", "gifs_so": "gifs.so"}
HOSTS = {
    "klipy": {"static.klipy.com", "static1.klipy.com", "static2.klipy.com"},
    "gifs_so": {"media.gifs.so"},
}
KEYS = {"gifs_so": "MOBSTER_GIFS_SO_KEY"}
PAGE = 16
EXPRESSION_KINDS = ("gif", "sticker", "clip", "static-meme")


class GifProviderUnavailable(RuntimeError):
    """Safe to show without leaking provider requests, keys, or response bodies."""


# Only optional server-side GIFS.so calls. Never affects KLIPY direct clients.
_gifs_so_circuit = DependencyCircuit()


def _read_gifs_so(url, headers):
    if os.getenv("MOBSTER_GIFS_SO_CIRCUIT_ENABLED", "").strip() != "1":
        return _read(url, headers)
    try:
        return _gifs_so_circuit.call(lambda: _read(url, headers), failure=GifProviderUnavailable)
    except CircuitUnavailable:
        raise GifProviderUnavailable("GIF provider temporarily unavailable") from None


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _key(provider):
    env = KEYS.get(provider)
    return os.getenv(env, "").strip() if env else ""


def _documented_client_key(name):
    """Only documented client app keys, never legacy/server credentials."""
    key = os.getenv(name, "").strip()
    return key if re.fullmatch(r"[A-Za-z0-9._~-]{1,180}", key) else None


def _klipy_client_key(account_id=None):
    # Once production is selected, require its own approved key. Never fall
    # back to a development key, even for the configured test owner.
    if os.getenv("MOBSTER_KLIPY_CLIENT_GIF_ENABLED", "").strip() == "1":
        production_key = _documented_client_key("MOBSTER_KLIPY_PRODUCTION_CLIENT_APP_KEY")
        # A promoted key may be reused only after the development key is
        # removed. Do not accidentally distribute the configured test key.
        if production_key == _documented_client_key("MOBSTER_KLIPY_DEV_CLIENT_APP_KEY"):
            return None
        return production_key
    try:
        if account_id is not None and uuid.UUID(str(account_id)) == uuid.UUID(
                os.getenv("MOBSTER_KLIPY_DEV_ACCOUNT_ID", "").strip()):
            return _documented_client_key("MOBSTER_KLIPY_DEV_CLIENT_APP_KEY")
    except (ValueError, TypeError, AttributeError):
        pass
    return None


def direct_klipy_enabled(account_id=None):
    # A call without an account (moderation approval) is production only.
    return _klipy_client_key(account_id) is not None


def klipy_client_config(account_id):
    """Authenticated capability only; never include this in public metadata."""
    if account_id is None or active_provider(account_id) != "klipy":
        return {"enabled": False}
    key = _klipy_client_key(account_id)
    if key is None:
        return {"enabled": False}
    result = {"enabled": True, "source": "klipy", "directClient": True,
              "clientAppKey": key}
    if expression_media_enabled(account_id):
        result["mediaKinds"] = list(EXPRESSION_KINDS)
    return result

def expression_media_enabled(account_id=None):
    return (os.getenv("MOBSTER_KLIPY_EXPRESSION_MEDIA_ENABLED", "").strip() == "1"
            and direct_klipy_enabled(account_id))

def _enabled(provider, account_id=None):
    return direct_klipy_enabled(account_id) if provider == "klipy" else bool(_key(provider))


def active_provider(account_id=None):
    """One provider per search grid; never merge or fail over within a query."""
    choice = os.getenv("MOBSTER_COMMENT_GIF_PROVIDER", "").strip()
    if choice:
        return choice if choice in PROVIDERS and _enabled(choice, account_id) else None
    return next((p for p in PROVIDERS if _enabled(p, account_id)), None)


def search_active(query="", page=0, *, account_id=None):
    provider = active_provider(account_id)
    if provider is None:
        return {"items": [], "nextPage": None, "enabled": False}
    if provider == "klipy":
        # Never proxy the client-side product. This capability response lets
        # older clients fail empty rather than spend a paid server API request.
        if not isinstance(query, str) or len(query) > 100 or type(page) is not int or not 0 <= page <= 30:
            raise ValueError("invalid GIF search")
        return {"items": [], "nextPage": None, "enabled": False,
                "directClient": True, "source": provider}
    return {**search(provider, query, page), "enabled": True, "source": provider}


def _read(url, headers=None):
    try:
        req = Request(url, headers={"Accept": "application/json", **(headers or {})})
        with build_opener(_NoRedirect).open(req, timeout=3) as response:
            data = response.read(512 * 1024 + 1)
        if len(data) > 512 * 1024:
            raise GifProviderUnavailable("GIF provider response is too large")
        obj = json.loads(data)
        if not isinstance(obj, dict):
            raise GifProviderUnavailable("Invalid GIF provider response")
        return obj
    except HTTPError as exc:
        if exc.code == 404:
            return {}
        raise GifProviderUnavailable("GIF provider temporarily unavailable") from None
    except (URLError, OSError, ValueError):
        raise GifProviderUnavailable("GIF provider temporarily unavailable") from None


def valid_ref(provider, key):
    if provider not in PROVIDERS or not isinstance(key, str):
        return False
    return re.fullmatch(r"[A-Za-z0-9_-]{1,180}", key) is not None


def _media(provider, url, extensions):
    if not isinstance(url, str) or not (0 < len(url) <= 2048):
        return None
    if any(ord(ch) < 33 for ch in url):
        return None
    try:
        parts = urlsplit(url)
        if (parts.scheme != "https" or parts.netloc not in HOSTS[provider]
                or not parts.path.lower().endswith(extensions) or parts.fragment):
            return None
    except ValueError:
        return None
    return url


def _obj(value):
    return value if isinstance(value, dict) else {}


def _label(value):
    return " ".join(value.split())[:160] if isinstance(value, str) else ""


def _entry(provider, raw):
    if not isinstance(raw, dict):
        return None
    if provider == "klipy":
        key = raw.get("slug")
        files = _obj(raw.get("file"))
        small = _obj(files.get("sm"))
        extra_small = _obj(files.get("xs"))
        media = _obj(small.get("gif")).get("url") or _obj(extra_small.get("gif")).get("url")
        preview = _obj(extra_small.get("jpg")).get("url") or _obj(small.get("jpg")).get("url")
    else:
        key = raw.get("id")
        media, preview = raw.get("gifUrl"), raw.get("thumbnailUrl")
    if not valid_ref(provider, key):
        return None
    media = _media(provider, media, (".gif", ".webp"))
    preview = _media(provider, preview, (".gif", ".webp", ".jpg", ".jpeg", ".png"))
    if media is None:
        return None
    title = _label(raw.get("title")) or "Reaction GIF"
    creator = _label(raw.get("username")) or _label(_obj(raw.get("user")).get("username"))
    source_url = raw.get("sourceUrl") or raw.get("url")
    source_hosts = {"klipy": {"klipy.com", "www.klipy.com"}, "gifs_so": {"gifs.so", "www.gifs.so"}}
    # Show provider-supplied source attribution as plain text, not an executable link.
    source = ""
    if isinstance(source_url, str):
        try:
            parsed = urlsplit(source_url)
            if parsed.scheme in {"http", "https"} and parsed.hostname:
                source = _label(parsed.hostname)
            if source in source_hosts[provider]:
                source = ""
        except ValueError:
            pass
    return {"provider": provider, "id": key, "title": title,
            "url": media, "previewUrl": preview or media,
            "attribution": creator or source}


def _request(provider, *, query="", page=0, key=None):
    if provider != "gifs_so":
        raise GifProviderUnavailable("GIF source requires a direct client")
    api_key = _key(provider)
    if not api_key:
        raise GifProviderUnavailable("GIF provider is not configured")
    endpoint = "https://gifs.so/api/rest/gifs"
    if key:
        body = _read_gifs_so(endpoint + "/" + quote(key, safe=""), {"x-api-key": api_key})
        return [body], False
    body = _read_gifs_so(endpoint + "?" + urlencode({"query": query, "limit": PAGE,
                                             "offset": page * PAGE}), {"x-api-key": api_key})
    if body.get("sponsors"):
        raise GifProviderUnavailable("GIF provider is not configured for ad-free use")
    return body.get("items"), type(body.get("nextOffset")) is int


def search(provider, query="", page=0):
    if provider not in PROVIDERS or not isinstance(query, str) or len(query) > 100:
        raise ValueError("invalid GIF search")
    if type(page) is not int or not 0 <= page <= 30:
        raise ValueError("invalid GIF page")
    rows, more = _request(provider, query=query.strip(), page=page)
    if not isinstance(rows, list):
        raise GifProviderUnavailable("Invalid GIF provider response")
    clean = []
    seen = set()
    for raw in rows[:PAGE]:
        if isinstance(raw, dict) and (raw.get("type") in {"ad", "advertisement"} or raw.get("advertisement")):
            raise GifProviderUnavailable("GIF provider is not configured for ad-free use")
        result = _entry(provider, raw)
        if result and result["id"] not in seen:
            clean.append(result)
            seen.add(result["id"])
    return {"items": clean, "nextPage": page + 1 if more and page < 30 else None}


def lookup(provider, key):
    if not isinstance(provider, str) or not valid_ref(provider, key):
        raise ValueError("invalid GIF reference")
    rows, _ = _request(provider, key=key)
    if isinstance(rows, list):
        for raw in rows[:PAGE]:
            item = _entry(provider, raw)
            if item and item["id"] == key:
                return item
    return None


def validate_delivery(provider, value):
    """Preserve original client delivery references; never fetch or copy media."""
    if provider != "klipy" or not isinstance(value, dict):
        raise ValueError("invalid expressive media delivery reference")
    required = {"url", "previewUrl", "title", "attribution"}
    kind = value.get("kind", "gif")
    if not isinstance(kind, str) or kind not in EXPRESSION_KINDS:
        raise ValueError("invalid expressive media kind")
    allowed = required | ({"kind"} if "kind" in value else set()) | ({"clipUrl"} if kind == "clip" else set())
    if set(value) != allowed:
        raise ValueError("invalid expressive media delivery fields")
    image_ext = (".gif", ".webp", ".jpg", ".jpeg", ".png")
    full_ext = (".gif", ".webp") if kind in {"gif", "clip"} else image_ext
    media = _media(provider, value["url"], full_ext)
    preview = _media(provider, value["previewUrl"], image_ext)
    if not media or not preview:
        raise ValueError("invalid GIF delivery URL" if kind == "gif" else "invalid expressive media delivery URL")
    for field in ("title", "attribution"):
        if not isinstance(value[field], str) or len(value[field]) > 320 or any(
                ord(ch) < 32 for ch in value[field]):
            raise ValueError("invalid expressive media delivery label")
    result = {"url": media, "previewUrl": preview, "title": value["title"],
              "attribution": value["attribution"]}
    if "kind" in value:
        result["kind"] = kind
    if kind == "clip":
        clip = _media(provider, value["clipUrl"], (".mp4", ".webm"))
        if not clip:
            raise ValueError("invalid clip delivery URL")
        result["clipUrl"] = clip
    return result


def delivery_kind(delivery):
    if isinstance(delivery, dict) and delivery.get("kind") in EXPRESSION_KINDS:
        return delivery["kind"]
    return "gif"


def reference(provider, key, delivery=None):
    if not provider or not key:
        return None
    result = {"provider": provider, "id": key}
    if delivery is not None:
        try:
            result["delivery"] = validate_delivery(provider, delivery)
        except ValueError:
            # Fail closed to identifier-only for any malformed persisted data.
            pass
    return result
