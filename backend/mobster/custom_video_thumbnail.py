"""Bounded custom video thumbnails and square audio covers for verified public catalogue media."""
import base64
import binascii
from io import BytesIO
import os
import re
import uuid
from urllib.parse import urlsplit
from PIL import Image, UnidentifiedImageError

MAX_INPUT = 36 * 1024
MAX_OUTPUT = 48 * 1024
# Explicit metadata budget protects a separate PostgreSQL store.
OWNER_LIMIT = 12 * 1024**2
TOTAL_LIMIT = 96 * 1024**2
PREFIX = "/media/custom-thumbnail/"
GATE = """ FROM mobster_custom_video_thumbnail t
JOIN content_item c ON c.content_id=t.content_id AND c.creator_account_id=t.owner_id
JOIN fluxhub_account a ON a.account_id=t.owner_id
WHERE t.content_id=%s AND c.source_type='catalogue_asset' AND c.media_type IN ('video','audio')
  AND c.visibility='public' AND c.publication_state='published'
  AND c.rights_state='cleared' AND c.moderation_state='approved'
  AND c.safety_state IN ('clean','unscanned') AND c.availability_state='available'
  AND c.deleted_at IS NULL AND a.account_status='active'
  AND EXISTS (SELECT 1 FROM fluxhub_content_storage_location l
    WHERE l.content_id=c.content_id AND l.state='healthy' AND l.verified_at IS NOT NULL
      AND l.deletion_status='not_requested'
      AND (l.retention_until IS NULL OR l.retention_until>now()))"""


def normalize(value, *, allow_square=False):
    if value is None:
        return None
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_INPUT * 4 // 3:
        raise ValueError("invalid custom thumbnail size")
    try:
        data = base64.b64decode(value, validate=True)
        if not 1 <= len(data) <= MAX_INPUT:
            raise ValueError("invalid custom thumbnail size")
        with Image.open(BytesIO(data), formats=["JPEG"]) as image:
            w, h = image.size
            if not ((1 <= w <= 640 and 1 <= h <= 360 and w*9 == h*16) or (allow_square and 1 <= w == h <= 640)):
                raise ValueError("custom artwork must be a bounded JPEG in the allowed aspect ratio")
            clean = Image.new("RGB", (w, h))
            clean.paste(image.convert("RGB"))
            for quality in (85, 70, 55, 40):
                stream = BytesIO()
                clean.save(stream, format="JPEG", quality=quality, optimize=True)
                if 1 <= len(stream.getvalue()) <= MAX_OUTPUT:
                    return stream.getvalue()
        raise ValueError("custom thumbnail exceeds normalized limit")
    except (binascii.Error, UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("invalid custom thumbnail") from exc


def validate_shape(data, mime):
    if data is None:
        return
    with Image.open(BytesIO(data), formats=["JPEG"]) as image:
        w, h = image.size
    if not ((mime.startswith("video/") and w * 9 == h * 16) or
            (mime.startswith("audio/") and w == h)):
        raise ValueError("custom artwork shape does not match media type")


def reserve_capacity(cur, owner, data):
    if data is None:
        return
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                ("mobster:custom-video-thumbnail:v1",))
    cur.execute("""SELECT COALESCE(sum(octet_length(jpeg_bytes)) FILTER (WHERE owner_id=%s),0),
        COALESCE(sum(octet_length(jpeg_bytes)),0) FROM mobster_custom_video_thumbnail""", (owner,))
    owned, total = cur.fetchone()
    if owned + len(data) > OWNER_LIMIT or total + len(data) > TOTAL_LIMIT:
        raise ValueError("custom thumbnail capacity unavailable")


def store(cur, content_id, owner, data):
    if data is None:
        return
    reserve_capacity(cur, owner, data)
    cur.execute("""INSERT INTO mobster_custom_video_thumbnail(content_id,owner_id,jpeg_bytes)
        SELECT content_id, creator_account_id, %s FROM content_item
        WHERE content_id=%s AND creator_account_id=%s AND media_type IN ('video','audio')
          AND source_type='catalogue_asset' AND publication_state='draft'""",
        (data,content_id,owner))
    if cur.rowcount != 1:
        raise ValueError("custom artwork requires creator-owned audio or video")
    cur.execute("UPDATE content_item SET has_thumbnail=TRUE WHERE content_id=%s", (content_id,))


def origin():
    value = (os.getenv("MOBSTER_CUSTOM_THUMBNAIL_ORIGIN") or os.getenv("RENDER_EXTERNAL_URL") or
             os.getenv("MOBSTER_HLS_PUBLIC_ORIGIN") or "").rstrip("/")
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+", value) or not urlsplit(value).hostname:
        return None
    return value


def authorized_url(asset):
    """Format a URL only for a caller that already evaluated GATE."""
    base = origin()
    try:
        asset = str(uuid.UUID(str(asset)))
    except (TypeError, ValueError, AttributeError):
        return None
    return base + "/v1" + PREFIX + asset if base else None


def url(connection, asset):
    base = origin()
    if not base:
        return None
    try:
        asset = str(uuid.UUID(str(asset)))
        # Optional custom posters must not interrupt old automatic poster delivery.
        with connection.transaction():
            with connection.cursor() as cur:
                cur.execute("SELECT 1" + GATE, (asset,))
                return authorized_url(asset) if cur.fetchone() else None
    except Exception:
        return None


def serve(api, environ, start_response):
    negotiate = os.getenv("MOBSTER_PUBLIC_THUMBNAIL_WEBP_ENABLED", "").strip().lower() == "true"
    def reply(status, data=b"", mime="image/jpeg"):
        headers = [("Content-Type", mime), ("Content-Length", str(len(data))),
                   ("Cache-Control", "private, no-store"), ("X-Content-Type-Options", "nosniff")]
        if negotiate:
            headers.append(("Vary", "Accept"))
        start_response(status, headers)
        return [data]
    if environ.get("REQUEST_METHOD", "GET").upper() != "GET":
        return reply("405 Method Not Allowed")
    try:
        asset = str(uuid.UUID(environ["PATH_INFO"][len(PREFIX):]))
        if environ["PATH_INFO"] != PREFIX + asset or environ.get("QUERY_STRING"):
            return reply("404 Not Found")
        # Public catalogue only, always recheck eligibility. Never serve drafts.
        with api.connection_factory() as db:
            with db.cursor() as cur:
                from .private_media_gateway import protected_asset
                if protected_asset(db,asset):
                    return reply("404 Not Found")
                cur.execute("SELECT t.jpeg_bytes" + GATE, (asset,))
                row = cur.fetchone()
                if not row:
                    return reply("404 Not Found")
                original = bytes(row[0])
                # Keep the existing owner share lock through optional bounded
                # conversion; don't extend the post-authorization race window.
                if negotiate:
                    from .public_thumbnail_representation import public_thumbnail_representations
                    data, mime = public_thumbnail_representations.select(original, environ.get("HTTP_ACCEPT", ""))
                else:
                    data, mime = original, "image/jpeg"
        return reply("200 OK", data, mime)
    except (ValueError, TypeError):
        return reply("404 Not Found")
    except Exception:
        return reply("503 Service Unavailable")
