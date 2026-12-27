"""Owner-only, size-bounded photo draft; not a public profile avatar."""
import base64
import binascii
from io import BytesIO

MAX_INPUT = 45 * 1024
MAX_OUTPUT = 32 * 1024


def sanitize_photo(encoded):
    from PIL import Image, ImageOps, UnidentifiedImageError
    if not isinstance(encoded, str) or not 0 < len(encoded) <= 4 * ((MAX_INPUT + 2) // 3):
        raise ValueError("invalid profile photo")
    try:
        data = base64.b64decode(encoded, validate=True)
        if not 0 < len(data) <= MAX_INPUT:
            raise ValueError("invalid profile photo")
        with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
            if not (0 < image.width <= 512 and 0 < image.height <= 512) or getattr(image, "n_frames", 1) != 1:
                raise ValueError("profile photo exceeds dimensions")
            decoded = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), (256, 256))
            clean = Image.new("RGB", decoded.size)
            clean.paste(decoded)
            for quality in (85, 75, 65, 50, 35):
                output = BytesIO()
                clean.save(output, format="JPEG", quality=quality)
                if 0 < output.tell() <= MAX_OUTPUT:
                    return output.getvalue()
    except (binascii.Error, UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, OverflowError):
        raise ValueError("invalid profile photo") from None
    raise ValueError("profile photo exceeds size limit")


def handle_photo_draft(connection, account_id, payload):
    # No caller-supplied owner or object identifiers; authenticated route owns scope.
    if not isinstance(payload, dict):
        raise ValueError("invalid photo operation")
    action = payload.get("action")
    with connection.cursor() as cur:
        if action == "get" and set(payload) == {"action"}:
            cur.execute("SELECT jpeg FROM mobster_profile_photo_draft WHERE account_id = %s AND expires_at > now()", (account_id,))
            row = cur.fetchone()
            return {"status": "private_draft", "jpeg": base64.b64encode(bytes(row[0])).decode("ascii")} if row else {"status": "none"}
        if action == "delete" and set(payload) == {"action"}:
            cur.execute("DELETE FROM mobster_profile_photo_draft WHERE account_id = %s", (account_id,))
            return {"status": "none"}
        if action == "upload" and set(payload) == {"action", "jpeg"}:
            # Constrain storage abuse to verified signup accounts. The temporary
            # email registration route and existing mobile verification are both valid.
            cur.execute("""SELECT 1 FROM mobster_verified_account_phone WHERE account_id = %s
                UNION ALL SELECT 1 FROM mobster_verified_account_email WHERE account_id = %s LIMIT 1""",
                (account_id, account_id))
            if not cur.fetchone():
                raise PermissionError("verified signup account required")
            data = sanitize_photo(payload["jpeg"])
            cur.execute("DELETE FROM mobster_profile_photo_draft WHERE expires_at <= now()")
            cur.execute("""INSERT INTO mobster_profile_photo_draft(account_id, jpeg) VALUES (%s,%s)
                ON CONFLICT(account_id) DO UPDATE SET jpeg = EXCLUDED.jpeg, updated_at = now(), expires_at = now() + interval '30 days'""",
                (account_id, data))
            return {"status": "private_draft"}
    raise ValueError("invalid photo operation")
