"""Platform-neutral external provider registry; metadata only, not playback grants."""
from types import MappingProxyType
import uuid

from urllib.parse import urlsplit, urlunsplit

from .provider_deduplication import DeduplicatingContinuation
from .open_music_discovery import search_open_music, OpenMusicUnavailable
from .video_provider_discovery import discover_video, VideoProviderUnavailable, source_url


class UnsupportedProviderSurface(ValueError):
    pass


class ProviderUnavailable(Exception):
    pass


def _openverse(secret, account, *, surface, term, cursor=None, session=None):
    if not isinstance(term, str) or any(ord(ch) < 32 for ch in term):
        raise ValueError("invalid query")
    term = " ".join(term.split()).casefold()
    if not 2 <= len(term) <= 100 or (cursor is None) != (session is None):
        raise ValueError("invalid query or continuation pair")
    if session is None:
        session = str(uuid.uuid4())
    else:
        try:
            if str(uuid.UUID(session)) != session:
                raise ValueError()
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("invalid provider session") from exc
    codec = DeduplicatingContinuation(secret)
    scope = codec.scope("openverse-gateway-v2", surface, term, [account, session])
    page, seen = codec.resolve_page(cursor, scope) if cursor is not None else (1, set())
    if not 1 <= page <= 5:
        raise ValueError("provider continuation outside bounds")
    result = search_open_music(term, page)
    items = []
    for track in result["items"][:20]:
        canonical = source_url(track["sourcePage"])
        if canonical is None:
            continue
        # Music sources may identify tracks by query string (e.g. ?id=...).
        # Preserve the query for identity, omit only the fragment.
        parts = urlsplit(canonical)
        canonical = urlunsplit(parts._replace(query=urlsplit(track["sourcePage"]).query))
        identity = "openverse:" + track["id"]
        if not codec.accept(seen, identity, canonical):
            continue
        items.append(dict(track, id=identity, provider="openverse",
            mediaType="audio", liveState="none", availabilityState="unknown",
            playbackPolicy="source_page_only", licenseVerified=False))
    following = result.get("nextPage")
    next_cursor = codec.issue_page(scope, following, seen) if type(following) is int and page < following <= 5 else None
    return {"provider": "openverse", "surface": surface, "feedSessionId": session,
            "items": items, "hasMore": next_cursor is not None,
            "nextCursor": next_cursor}


# Explicit registration only: no dynamic imports or user-defined upstream URLs.
PROVIDERS = MappingProxyType({
    "peertube": (frozenset({"home", "live"}), discover_video),
    "openverse": (frozenset({"music"}), _openverse),
})
PROVIDER_PATHS = MappingProxyType({"/feed/providers/" + name: name for name in PROVIDERS})
OPENVERSE_PATHS = frozenset({"/music/discover/openverse", "/feed/providers/openverse"})


def discover_provider(provider, secret, account, *, surface, term, cursor=None, session=None):
    entry = PROVIDERS.get(provider)
    if entry is None:
        raise ValueError("unknown provider")
    surfaces, adapter = entry
    if surface not in surfaces:
        raise UnsupportedProviderSurface("provider does not support this surface")
    try:
        return adapter(secret, account, surface=surface, term=term, cursor=cursor, session=session)
    except (OpenMusicUnavailable, VideoProviderUnavailable) as exc:
        raise ProviderUnavailable() from exc
