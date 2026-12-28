"""Resolve public-page discussion identity without requesting external media."""
import hashlib
import re
import uuid
from urllib.parse import urlsplit, urlunsplit, parse_qs, parse_qsl, quote, unquote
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
    from .video_search import document_page, video_navigation_url, identity
    from .video_discovery_urls import plain_page
    parsed, host = _public_reference(raw)
    url = urlunsplit(parsed)
    # The shared watch-page boundary excludes arbitrary path syntax, direct
    # media and player URLs. Allow a stable query identifier only when the
    # exact canonical identity already exists in the serving index below.
    path_only = urlunsplit((parsed.scheme, parsed.hostname, parsed.path, "", ""))
    if (not plain_page(path_only) or document_page(url) or video_navigation_url(url)
            or parsed.path.casefold().endswith((".m4v", ".m4s", ".ts", ".m3u", ".m4a", ".ogv", ".flv", ".3gp"))):
        raise ValueError("unsupported external video reference")
    # Known providers must use their canonical forms, not a second index thread.
    if host in {"youtube.com","m.youtube.com","music.youtube.com","youtu.be","youtube-nocookie.com",
                "instagram.com","m.instagram.com","x.com","twitter.com","mobile.twitter.com",
                "mobile.x.com","facebook.com","m.facebook.com","web.facebook.com","fb.watch",
                "soundcloud.com","bandcamp.com","commons.wikimedia.org","upload.wikimedia.org"} or host.endswith(".bandcamp.com"):
        raise ValueError("use a canonical provider video URL")
    key = identity(url)
    if len(key) > 2048:
        raise ValueError("invalid index identity")
    # Production SearchGateway serves public_index=True. Use that same
    # admitted, fresh metadata view (not the general-audience certificate
    # view) and retain explicit blocked/restricted and disabled-origin rules.
    from .video_index import retrieval_source
    source = retrieval_source(public_index=True)
    cur.execute(f"""SELECT canonical_key FROM {source}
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


def valid_scope_external_key(key):
    """Validate only canonical known-provider public media IDs in the realtime scope."""
    if not isinstance(key, str) or not 1 <= len(key) <= 512:
        return False
    kind, separator, value = key.partition(":")
    if not separator:
        return False
    if kind == "youtube":
        url = "https://youtu.be/" + value
    elif kind == "instagram":
        url = "https://instagram.com/p/" + value
    elif kind == "x":
        ident, sep, clip = value.partition(":")
        url = "https://x.com/i/web/status/" + ident + ("/video/" + clip if sep else "")
    elif kind == "facebook":
        url = "https://facebook.com/reel/" + value
    elif kind == "archive":
        url = "https://archive.org/details/" + value
    elif kind == "soundcloud":
        url = "https://soundcloud.com/" + value
    elif kind == "bandcamp":
        artist, sep, track = value.partition("/")
        if not sep:
            return False
        url = "https://" + artist + ".bandcamp.com/track/" + track
    elif kind == "commons-audio":
        url = "https://commons.wikimedia.org/wiki/File:" + value
    elif kind == "peertube":
        host, _, ident = value.partition(":")
        url = "https://" + host + "/videos/watch/" + ident
    else:
        return False
    try:
        return canonical_external_key(url) == key
    except ValueError:
        return False


def _external_counts(cur, owner, key):
    from .comment_service import discussion_comment_counts
    from .library_service import public_video_like_count
    likes = public_video_like_count(cur, owner, key)
    cur.execute("SELECT target_id FROM mobster_discussion_target WHERE external_key=%s", (key,))
    row = cur.fetchone()
    post = str(row[0]) if row else None
    counts = discussion_comment_counts(cur, owner, post) if post else {
        "commentCount": 0, "pendingCommentCount": 0}
    result = {**counts, "likeCount": likes, "discussionId": post}
    if valid_scope_external_key(key):
        result["externalKey"] = key
    return result


def external_engagement_scope(connection, account_id, key):
    owner = _id(account_id)
    if not valid_scope_external_key(key):
        raise ValueError("invalid public video identity")
    with connection.cursor() as cur:
        cur.execute("SELECT 1 FROM fluxhub_account WHERE account_id=%s AND account_status='active'",(owner,))
        if not cur.fetchone():
            raise PermissionError("active account required")
        return _external_counts(cur, owner, key)


def discussion_count(connection, account_id, payload):
    """Read viewer-authorized counts; never create a discussion or fetch a provider."""
    from .comment_service import _eligible, discussion_comment_counts
    from .community_reactions import public_post_like_count
    from .library_service import public_video_like_count
    owner = _id(account_id)
    if not isinstance(payload, dict) or set(payload) not in ({"url"}, {"postId"}):
        raise ValueError("video URL or post ID required")
    with connection.cursor() as cur:
        if "postId" in payload:
            post = _id(payload["postId"])
            creator = _eligible(cur, owner, post)
            counts = discussion_comment_counts(cur, owner, post)
            if creator is None:
                cur.execute("SELECT external_key FROM mobster_discussion_target WHERE target_id=%s", (post,))
                row = cur.fetchone()
                if not row:
                    raise ValueError("discussion unavailable")
                key = row[0]
                likes = public_video_like_count(cur, owner, key)
            else:
                likes = public_post_like_count(cur, owner, post)
            return {**counts, "likeCount": likes, "discussionId": post}
        cur.execute("SELECT 1 FROM fluxhub_account WHERE account_id=%s AND account_status='active'", (owner,))
        if not cur.fetchone():
            raise PermissionError("active account required")
        key = external_discussion_key(cur, payload["url"])
        return _external_counts(cur, owner, key)
