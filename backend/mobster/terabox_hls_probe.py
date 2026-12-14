"""Internal, non-public HLS capability probe for approved TeraBox connections.

No viewer route, no token exposure, no claim that CDN playback is authorized.
Only a sanitized summary leaves this module.
"""
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, unquote, urlsplit

import requests

from .creator_multipart_service import MultipartUnavailable
from .terabox import require, trusted_url

MAX_MANIFEST_BYTES = 1024 * 1024
RENDITIONS = {
    "video": ("M3U8_AUTO_480", "M3U8_AUTO_720", "M3U8_AUTO_1080"),
    "audio": ("M3U8_MP3_128",),
}
# Start with the documented CDN host; expand only after provider verification.
CDN_HOSTS = frozenset({"v1.terabox.com"})
SECRET_KEYS = {"accesstoken", "accesstokens", "refreshtoken", "authorization",
               "clientsecret", "privatesecret", "token", "cookie", "password"}


def validate_manifest(raw, access_token, *, hosts=CDN_HOSTS):
    """Accept a narrow, complete, unencrypted VOD media playlist.

    Reject unknown tags (including URI-bearing tags), relative URLs, nested
    playlists and credentials. Do not return URLs or provider identifiers.
    """
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_MANIFEST_BYTES)
    require(isinstance(access_token, str) and bool(access_token))
    try:
        manifest = raw.decode("utf-8", errors="strict")
        decoded = manifest
        for _ in range(3):
            require(access_token not in decoded)
            decoded = unquote(decoded)
        require(access_token not in decoded)
        lines = manifest.splitlines()
        require(lines and lines[0] == "#EXTM3U")
        pending = None
        count = 0
        duration = Decimal(0)
        target_duration = None
        ended = False
        for line in lines[1:]:
            if not line:
                continue
            require(not ended and line == line.strip() and line.isprintable())
            if line.startswith("#EXTINF:"):
                require(pending is None and re.fullmatch(r"#EXTINF:[0-9]{1,6}(?:\.[0-9]{1,6})?,", line))
                pending = Decimal(line[8:-1])
                require(pending > 0)
            elif line.startswith("#EXT-X-TARGETDURATION:"):
                require(pending is None and target_duration is None and
                        re.fullmatch(r"#EXT-X-TARGETDURATION:[0-9]{1,6}", line))
                target_duration = int(line.split(":")[1])
                require(target_duration > 0)
            elif line == "#EXT-X-ENDLIST":
                require(pending is None and count > 0)
                ended = True
            elif line in {"#EXT-X-DISCONTINUITY", "#EXT-X-PLAYLIST-TYPE:VOD"} or re.fullmatch(
                    r"#EXT-X-(?:VERSION|MEDIA-SEQUENCE):[0-9]{1,10}", line):
                require(pending is None)
            else:
                require(pending is not None and not line.startswith("#"))
                trusted_url(line)
                parsed = urlsplit(line)
                require(parsed.hostname in hosts and parsed.path.startswith("/video/")
                        and not parsed.path.lower().endswith((".m3u8", ".mpd")))
                for key, value in parse_qsl(parsed.query, keep_blank_values=True, max_num_fields=128):
                    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
                    require(normalized not in SECRET_KEYS and access_token not in value)
                    require(not re.search(r"https?://", value, re.I))
                duration += pending
                pending = None
                count += 1
        require(ended and pending is None and target_duration is not None and count > 0)
        return {"segmentCount": count, "durationSeconds": float(duration),
                "targetDurationSeconds": target_duration}
    except (ValueError, InvalidOperation, UnicodeError):
        raise MultipartUnavailable("unsupported TeraBox HLS manifest") from None


def probe(transfer, target, version, media_type, rendition):
    """Fetch metadata only, for an already approved connection.

    The caller must be an authorized server operator. This does not test
    segment access, expiry, integrity of transcoded data or commercial rights.
    No credentials or playlist text are returned or logged.
    """
    require(rendition in RENDITIONS.get(media_type, ()))
    transfer._check(target)
    # Recheck the exact original object's identity, path and size first.
    transfer.link(target, version)
    path = transfer.manifest(target)[0]
    endpoint = trusted_url(transfer.api + "/openapi/api/streaming")
    try:
        with requests.get(endpoint, params={"access_tokens": transfer.token,
                          "path": path, "type": rendition}, stream=True,
                          timeout=(5, 25), allow_redirects=False) as response:
            require(response.status_code == 200)
            data = bytearray()
            for chunk in response.iter_content(16384):
                require(len(data) + len(chunk) <= MAX_MANIFEST_BYTES)
                data.extend(chunk)
            result = validate_manifest(bytes(data), transfer.token)
            return {"rendition": rendition, **result, "directDeliveryVerified": False}
    except (requests.RequestException, ValueError):
        raise MultipartUnavailable("TeraBox HLS probe unavailable") from None
