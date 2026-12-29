"""Resolve public-page discussion identity without requesting external media."""
import hashlib
import re
import uuid
from urllib.parse import urlsplit, parse_qs, parse_qsl, quote, unquote
from .notification_service import _id

YT = re.compile(r"[A-Za-z0-9_-]{11}")
TOKEN = re.compile(r"[A-Za-z0-9_-]{1,128}")
HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}")


def _public_reference(raw):
    """Validate URL shape without ever resolving, following or requesting it."""
    from .video_search import public_url
    url = public_url(raw)
    if not url:
        raise ValueError("invalid public video reference")
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if not HOST.fullmatch(host):
        raise ValueError("invalid public video reference")
    # Signed delivery URLs and client credentials are not stable public
    # discussion identities, even when a provider alias could ignore them.
    for name, _ in parse_qsl(parsed.query, keep_blank_values=True, max_num_fields=64):
        normalized = re.sub(r"[^a-z0-9]", "", name.casefold())
        if (normalized in {"token","accesstoken","authtoken","session","sessionid",
                           "sid","auth","authorization","password","secret","signature",
                           "sig","expires","expiry","exp","key","apikey","credential",
                           "policy","keypairid","jwt","h","hash"}
                or normalized.startswith(("xamz", "xgoog"))):
            raise ValueError("private or signed video reference")
    return parsed, host


def canonical_external_key(raw):
    parsed, host = _public_reference(raw)
    parts = parsed.path.strip("/").split("/")
    if host in {"youtube.com","m.youtube.com","music.youtube.com","youtu.be","youtube-nocookie.com"}:
        ident = (parts[0] if host == "youtu.be" and len(parts) == 1 else
                 parts[1] if len(parts) == 2 and parts[0] in {"shorts","embed","live"} else
                 parse_qs(parsed.query).get("v", [""])[0] if parts == ["watch"] else "")
        if YT.fullmatch(ident):
            return "youtube:" + ident
        raise ValueError("invalid YouTube video reference")
    if host in {"instagram.com","m.instagram.com"}:
        if len(parts) == 2 and parts[0] in {"p","reel","reels","tv"} and TOKEN.fullmatch(parts[1]):
            return "instagram:" + parts[1]
        raise ValueError("invalid Instagram reference")
    if host in {"x.com","twitter.com","mobile.twitter.com","mobile.x.com"}:
        match = re.fullmatch(r"/(?:[A-Za-z0-9_]+|i/web)/status/([0-9]{1,24})(?:/video/([1-4]))?/?", parsed.path)
        if match:
            return "x:" + match[1] + (":" + match[2] if match[2] and match[2] != "1" else "")
        raise ValueError("invalid X reference")
    if host in {"facebook.com","m.facebook.com","web.facebook.com","fb.watch"}:
        if host == "fb.watch":
            raise ValueError("use a canonical Facebook video URL")
        match = re.fullmatch(r"/(?:[^/]+/)?(?:videos|reel)/([0-9]{1,24})/?", parsed.path)
        ident = match[1] if match else parse_qs(parsed.query).get("v", [""])[0] if parts == ["watch"] else ""
        if re.fullmatch(r"[0-9]{1,24}", ident):
            return "facebook:" + ident
        raise ValueError("invalid Facebook reference")
    if host == "archive.org" and len(parts) == 2 and parts[0] == "details" and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}",parts[1]):
        return "archive:" + parts[1]
    # Music discovery exposes explicit public track pages, not signed audio
    # delivery URLs. The thread is metadata-only; never retrieve the audio.
    if host == "soundcloud.com":
        reserved = {"discover", "search", "stream", "charts", "you", "upload", "settings",
                    "terms", "pages", "stations", "tracks", "sets", "albums", "reposts",
                    "likes", "popular-tracks", "followers", "following"}
        if (not parsed.query and len(parts) == 2 and all(re.fullmatch(r"[A-Za-z0-9_-]{1,128}", p) for p in parts)
                and not any(p.casefold() in reserved for p in parts)):
            return "soundcloud:" + "/".join(parts)
        raise ValueError("invalid SoundCloud track reference")
    if host.endswith(".bandcamp.com"):
        artist = host.removesuffix(".bandcamp.com")
        if (not parsed.query and re.fullmatch(r"[a-z0-9-]{1,63}", artist)
                and len(parts) == 2 and parts[0] == "track" and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", parts[1])):
            return "bandcamp:" + artist + "/" + parts[1]
        raise ValueError("invalid Bandcamp track reference")
    if host == "commons.wikimedia.org":
        path = unquote(parsed.path, errors="strict")
        if not parsed.query and path.startswith("/wiki/File:"):
            name = path.removeprefix("/wiki/File:").replace(" ", "_")
            if (name and not any(ch in name for ch in "/\\?#") and not any(ord(ch) < 32 for ch in name)
                    and re.search(r"\.(mp3|ogg|opus|wav|flac|m4a|oga)$", name, re.I)):
                encoded = quote(name, safe="_-.()")
                if len(encoded) <= 480:
                    return "commons-audio:" + encoded
        raise ValueError("invalid Commons audio file reference")
    # Federated PeerTube UUID is namespaced by its public instance host.
    if len(parts) == 3 and parts[:2] in (["videos","watch"],["videos","embed"]):
        try:
            return "peertube:" + host + ":" + str(uuid.UUID(parts[2]))
        except ValueError:
            pass
    raise ValueError("unsupported external video reference")


def indexed_external_key(cur, raw):
    """Only a fresh, admitted index record can create an unknown-site thread.

    Store a digest rather than a URL/query string. Never fetch a client URL.
    """
    from .video_search import public_url, document_page, video_navigation_url, identity
    _, host = _public_reference(raw)
    url = public_url(raw)
    if not url or document_page(url) or video_navigation_url(url):
        raise ValueError("unsupported external video reference")
    # Known providers must use their canonical forms, not a second index thread.
    if host in {"youtube.com","m.youtube.com","music.youtube.com","youtu.be","youtube-nocookie.com",
                "instagram.com","m.instagram.com","x.com","twitter.com","mobile.twitter.com",
                "mobile.x.com","facebook.com","m.facebook.com","web.facebook.com","fb.watch",
                "soundcloud.com","bandcamp.com","commons.wikimedia.org","upload.wikimedia.org"} or host.endswith(".bandcamp.com"):
        raise ValueError("use a canonical provider media URL")
    key = identity(url)
    if len(key) > 2048:
        raise ValueError("invalid index identity")
    cur.execute("""SELECT canonical_key FROM mobster_general_video_search_document
        WHERE canonical_key=%s AND admission_kind='primary_watch'
          AND observed_at >= now()-interval '30 days'""", (key,))
    row = cur.fetchone()
    if not row:
        raise ValueError("video is not in the eligible index")
    return "indexed:" + hashlib.sha256(row[0].encode("utf-8")).hexdigest()


def external_discussion_key(cur, raw):
    try:
        return canonical_external_key(raw)
    except ValueError:
        return indexed_external_key(cur, raw)


def resolve_discussion(connection, account_id, payload):
    owner = _id(account_id)
    if not isinstance(payload,dict) or set(payload) != {"url"}:
        raise ValueError("video URL required")
    with connection.cursor() as cur:
        cur.execute("SELECT 1 FROM fluxhub_account WHERE account_id=%s AND account_status='active'",(owner,))
        if not cur.fetchone():
            raise PermissionError("active account required")
        key = external_discussion_key(cur, payload["url"])
        cur.execute("""INSERT INTO mobster_discussion_target(target_id,external_key)
            VALUES (%s,%s) ON CONFLICT (external_key) DO NOTHING""", (str(uuid.uuid4()),key))
        cur.execute("SELECT target_id FROM mobster_discussion_target WHERE external_key=%s", (key,))
        target = cur.fetchone()
    return {"postId":str(target[0]), "source":"external", "scope":"mobster"}


def discussion_count(connection, account_id, payload):
    """Read the existing Mobster discussion count without creating a target.

    Known public provider aliases share the same identity; unsupported or
    no-longer-admitted URLs fail closed. No provider fetches or writes.
    """
    from .comment_service import _eligible, public_comment_count
    from .community_reactions import public_post_like_count
    from .library_service import public_video_like_count
    owner = _id(account_id)
    if isinstance(payload, dict) and set(payload) == {"postIds"}:
        from .realtime_scopes import reaction_snapshot
        raw = payload["postIds"]
        if not isinstance(raw, list) or not 1 <= len(raw) <= 12:
            raise ValueError("one to twelve post IDs required")
        ids = [_id(value) for value in raw]
        if len(set(ids)) != len(ids):
            raise ValueError("unique post IDs required")
        with connection.cursor() as cur:
            cur.execute("SELECT 1 FROM fluxhub_account WHERE account_id=%s AND account_status='active'", (owner,))
            if not cur.fetchone():
                raise PermissionError("active account required")
        return reaction_snapshot(connection, owner, ids)
    if not isinstance(payload, dict) or set(payload) not in ({"url"}, {"postId"}):
        raise ValueError("video URL or post ID required")
    with connection.cursor() as cur:
        if "postId" in payload:
            post = _id(payload["postId"])
            _eligible(cur, owner, post)
            return {"commentCount": public_comment_count(cur, owner, post),
                    "likeCount": public_post_like_count(cur, owner, post)}
        else:
            cur.execute("SELECT 1 FROM fluxhub_account WHERE account_id=%s AND account_status='active'", (owner,))
            if not cur.fetchone():
                raise PermissionError("active account required")
            key = external_discussion_key(cur, payload["url"])
            likes = public_video_like_count(cur, owner, key)
            cur.execute("SELECT target_id FROM mobster_discussion_target WHERE external_key=%s", (key,))
            row = cur.fetchone()
            if row is None:
                return {"commentCount": 0, "likeCount": likes}
            post = str(row[0])
        return {"commentCount": public_comment_count(cur, owner, post), "likeCount": likes}
