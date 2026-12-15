"""Server-side boundary for Mobster-compatible Mobster feed ranking.

This module is deliberately framework-neutral. The API layer must hydrate all
candidate/event metadata from trusted database records before calling it.
"""
import base64
import unicodedata
import re
from datetime import datetime, timezone

from . import engine, community_affinity, vector_index
from ..video_search import tokens as search_tokens


_EVENT_NAMES = {
    "share": "share_intent",
    "impression": "impression",
    "watch_start": "watch_start",
    "watch_duration": "watch_duration",
    "watch_complete": "watch_complete",
    "replay": "replay",
    "like": "like",
    "unlike": "unlike",
    "dislike": "dislike",
    "undislike": "undislike",
    "save": "save",
    "unsave": "unsave",
    "swipe_away": "swipe_away",
    "not_interested": "not_interested",
    "undo_not_interested": "undo_not_interested",
    "satisfied": "satisfied",
    "image_open": "image_open",
    "image_view_duration": "image_view_duration",
    "image_zoom": "image_zoom",
    "image_close": "image_close",
    "text_open": "text_open",
    "text_view_duration": "text_view_duration",
    "text_expand": "text_expand",
}


def stable_identity_key(content_id):
    """Return the same opaque, non-network identity used by the Android adapter."""
    value = str(content_id or "").strip()
    if not value:
        raise ValueError("content_id is required")
    encoded = base64.urlsafe_b64encode(value.encode("utf-8")).decode("ascii").rstrip("=")
    return "fluxhub-content:" + encoded


def _epoch_millis(value):
    if isinstance(value, (int, float)):
        return int(value)
    raw = str(value or "").strip()
    if not raw:
        return 0
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp() * 1000)
    except (TypeError, ValueError, OverflowError):
        return 0


def coarse_language_hints(header):
    """Read only bounded base language codes, never region or location."""
    if not isinstance(header,str) or len(header)>256:
        return []
    result=[]
    for entry in header.split(",")[:8]:
        parts=entry.strip().split(";")
        tag=parts[0].lower()
        if not re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8}){0,3}",tag):
            continue
        if len(parts)>1:
            if len(parts)!=2 or not re.fullmatch(r"q=(?:0(?:\.[0-9]{1,3})?|1(?:\.0{1,3})?)",parts[1].strip()):
                continue
            if float(parts[1].strip()[2:])==0:
                continue
        base=tag.split("-",1)[0]
        if base not in result and base!="und":
            result.append(base)
        if len(result)==3:
            break
    return result


def adapt_candidate(record):
    """Map trusted catalogue metadata; never accept a delivery URL as identity."""
    if not isinstance(record, dict):
        raise ValueError("candidate must be an object")
    content_id = str(record.get("contentId") or record.get("content_id") or "").strip()
    creator_id = str(record.get("creatorId") or record.get("creator_id") or "").strip()
    title = str(record.get("title") or "").strip()
    if not content_id or not creator_id or not title:
        raise ValueError("candidate requires content ID, creator ID and title")
    media_type = str(record.get("mediaType") or record.get("media_type") or "video").lower()
    if media_type not in {"text", "image", "video", "audio", "file"}:
        raise ValueError("unsupported media type")
    topics = record.get("topicNames") or record.get("topic_names") or []
    if not isinstance(topics, list):
        topics = []
    item = {
        "url": stable_identity_key(content_id),
        "content_id": content_id,
        "title": title,
        "uploader": str(record.get("creatorName") or record.get("creator_name") or ""),
        "creator_id": creator_id,
        "platform": "Mobster",
        "category": " ".join(str(topic).strip() for topic in topics if str(topic).strip()),
        "topic": " ".join(str(topic).strip() for topic in topics if str(topic).strip()),
        "duration": max(0, int(record.get("durationMs") or record.get("duration_ms") or 0) // 1000),
        "thumbnail": "present" if record.get("hasThumbnail") or record.get("has_thumbnail") else "",
        "view_count": max(0, int(record.get("viewCount") or record.get("view_count") or 0)),
        "content_quality_score": record.get("contentQualityScore", record.get("content_quality_score", 0.0)),
        "playability_score": record.get("playabilityScore", record.get("playability_score", 0.0)),
        "media_type": media_type,
    }
    published = _epoch_millis(record.get("publishedAt") or record.get("published_at"))
    if published > 0:
        item["upload_date"] = datetime.fromtimestamp(
            published / 1000.0, timezone.utc
        ).strftime("%Y%m%d")
    language = str(record.get("language") or "").strip()
    if language:
        item["language"] = language
    return item


def adapt_profile(profile, interaction_catalogue=None):
    """Translate verified events using server-hydrated content metadata.

    Client event payloads provide IDs and interaction measurements only. Titles,
    creator identity, media type and topics come from the canonical catalogue.
    """
    interaction_catalogue = interaction_catalogue or {}
    source = profile if isinstance(profile, dict) else {}
    result = {
        key: source.get(key, default)
        for key, default in (
            ("personalization_strength", 0.65),
            ("followed_creators", []),
            ("followed_creator_ids", []),
            ("followed_creator_keys", []),
            ("external_subscription_keys", []),
            ("watched_titles", []),
            ("searched_queries", []),
            ("liked_titles", []),
            ("disliked_titles", []),
            ("skipped_titles", []),
            ("saved_titles", []),
            ("creator_affinity", {}),
            ("topic_affinity", {}),
            ("preferred_languages", []),
            ("active_query", ""),
            ("reference_ranker", {}),
            ("adaptive_ranker", {}),
        )
    }
    events = []
    seen = []
    blocked_state = {}
    raw_events = source.get("feedback_events") or source.get("events") or []
    seen_event_ids = set()
    for event in raw_events[-500:]:
        if not isinstance(event, dict):
            continue
        event_id = str(event.get("eventId") or event.get("event_id") or "").strip()
        content_id = str(event.get("contentId") or event.get("content_id") or "").strip()
        if not event_id or event_id in seen_event_ids:
            continue
        trusted = interaction_catalogue.get(content_id)
        if not isinstance(trusted, dict):
            continue
        seen_event_ids.add(event_id)
        event_type = str(event.get("eventType") or event.get("event_type") or event.get("type") or "").lower()
        mapped_type = _EVENT_NAMES.get(event_type)
        if not content_id or not mapped_type:
            continue
        identity = stable_identity_key(content_id)
        at = _epoch_millis(event.get("occurredAt") or event.get("occurred_at") or event.get("at"))
        if at <= 0:
            continue
        media_type = str(trusted.get("mediaType") or trusted.get("media_type") or "video").lower()
        duration_ms = max(0, int(trusted.get("durationMs") or trusted.get("duration_ms") or 0))
        active_ms = min(86_400_000, max(0, int(event.get("activeDurationMs") or event.get("active_duration_ms") or 0)))
        watched_ms = min(86_400_000, max(0, int(event.get("watchedDurationMs") or event.get("watched_duration_ms") or 0)))
        topics = trusted.get("topicNames") or trusted.get("topic_names") or []
        trusted_topic = " ".join(str(topic).strip() for topic in topics if str(topic).strip()) if isinstance(topics, list) else ""
        value = watched_ms // 1000 if mapped_type == "watch_duration" else (
            active_ms // 1000 if mapped_type in {"image_view_duration", "text_view_duration"} else 0
        )
        row = {
            "url": identity,
            "content_id": content_id,
            "type": mapped_type,
            "title": str(trusted.get("title") or ""),
            "creator": str(trusted.get("creatorName") or trusted.get("creator_name") or ""),
            "creator_id": str(trusted.get("creatorId") or trusted.get("creator_id") or ""),
            "platform": "Mobster",
            "topic": trusted_topic,
            "query": "",
            "media_type": media_type,
            "value": value,
            "duration": duration_ms // 1000,
            "at": at,
            "surface": str(event.get("surface") or "home"),
            "position": min(10000, max(0, int(event.get("position", 0)))),
        }
        events.append(row)
        if mapped_type == "impression":
            seen.append(identity)
        elif mapped_type in {"not_interested", "undo_not_interested"}:
            blocked_state[identity] = mapped_type == "not_interested"
    result["feedback_events"] = events[-500:]
    result["seen_urls"] = list(dict.fromkeys(seen))[-1000:]
    result["blocked_urls"] = [key for key, blocked in blocked_state.items() if blocked]
    return result


RANKING_SERVING_VERSION = "mobster-server-multitask-v1"


def ranking_context(surface):
    """Public, versioned diagnostics only; never expose user features or scores."""
    if surface not in {"home", "shorts", "topic", "search", "creator", "music", "live"}:
        raise ValueError("unsupported feed surface")
    return {"rankerVersion": RANKING_SERVING_VERSION, "surface": surface}


def native_music_query_order(keys, originals, query):
    """Query-first order over the existing bounded, eligible native music window.

    Reuse the existing recommendation order as the behavioral tie-breaker.
    Hashed metadata similarity is lexical evidence, not pretrained semantics.
    No invented regional popularity, external provider requests or new model.
    """
    def normalized(value):
        return " ".join(unicodedata.normalize("NFKC",str(value or "")).casefold().split())
    exact_query=normalized(query)
    if not exact_query:
        return list(keys)
    q=search_tokens(query)
    qset=set(q)
    qvector=vector_index.encode_title(query)
    def score(pair):
        position,key=pair
        row=originals[key]
        title=search_tokens(row.get("title") or "")
        artist=search_tokens(row.get("creatorName") or row.get("creator_name") or "")
        tags=row.get("topicNames") or row.get("topic_names") or []
        if not isinstance(tags,list):
            tags=[]
        metadata=" ".join([str(row.get("title") or ""),str(row.get("creatorName") or row.get("creator_name") or ""),
                           " ".join(str(tag) for tag in tags[:12]),str(row.get("language") or "")])
        # Exact title, then exact artist, then title phrase/prefix, then
        # full title/artist token coverage, then other admitted metadata.
        if normalized(row.get("title"))==exact_query:
            tier=5
        elif normalized(row.get("creatorName") or row.get("creator_name"))==exact_query:
            tier=4
        elif q and (title[:len(q)]==q or any(title[i:i+len(q)]==q for i in range(len(title)-len(q)+1))):
            tier=3
        elif qset and qset <= set(title+artist):
            tier=2
        else:
            tier=1
        # Retrieval supplies the authoritative SQL tier for real catalogue rows.
        # The pure metadata fallback is retained for callers without SQL metadata.
        tier=row.get("searchTier",tier)
        lex=len(qset & set(title+artist))/max(1,len(qset))
        vector=vector_index.encode_title(metadata)
        similarity=max(0.,sum(a*b for a,b in zip(qvector,vector))) if qvector and vector else 0.
        # The existing ranker already incorporates engagement, retention,
        # freshness and session signals. Bound its influence within a tier.
        behavior=1.-position/max(1,len(keys)-1)
        return (-tier,-(.45*lex+.25*similarity+.10*behavior),position)
    return [key for _,key in sorted(enumerate(keys),key=score)]


def rank_feed_candidates(candidates, profile=None, surface="home", *, eligibility_filtered=False,
                         interaction_catalogue=None, community_neighbors=None, current_public_ids=None):
    """Rank a pre-filtered catalogue page; eligibility must be asserted by the caller.

    The database query/API layer must exclude unpublished, private, blocked,
    rights-restricted, quarantined, stale-scan and otherwise ineligible records
    before calling this function. Ranking is never an eligibility decision.
    """
    if eligibility_filtered is not True:
        raise ValueError("candidate eligibility must be enforced before ranking")
    if surface not in {"home", "shorts", "topic", "search", "creator", "music", "live"}:
        raise ValueError("unsupported feed surface")
    prepared = []
    originals = {}
    for record in candidates or []:
        item = adapt_candidate(record)
        if surface == "music" and item["media_type"] != "audio":
            continue
        identity = item["url"]
        if identity in originals:
            continue
        prepared.append(item)
        originals[identity] = record
    trusted = adapt_profile(profile, interaction_catalogue)
    boosts = {}
    # The optional graph is an internal server argument, never a client profile field.
    # Absent a separately consented snapshot and a current public-ID check, stay neutral.
    if community_neighbors and current_public_ids and surface in {"home", "shorts", "music"}:
        eligible_ids = {item["content_id"] for item in prepared} & set(current_public_ids)
        blocked = set(trusted.get("blocked_urls", []))
        public_keys = {stable_identity_key(key): key for key in current_public_ids}
        seeds = [public_keys[item["url"]] for item, label, _ in reversed(engine._event_examples(trusted, surface))
                 if label > 0 and item.get("url") in public_keys and item.get("url") not in blocked]
        raw_boosts = community_affinity.candidate_boosts(community_neighbors, seeds, eligible_ids=eligible_ids)
        boosts = {stable_identity_key(key): value for key, value in raw_boosts.items()}
    ranked = engine.rank_candidates(prepared, trusted, surface=surface, community_boosts=boosts)
    # Ranking may demote recent exposures, but must not consume their positions
    # in a keyset window. Explicit blocks remain excluded.
    keys = list(dict.fromkeys(item["url"] for item in ranked if item.get("url") in originals))
    returned = set(keys)
    blocked = set(trusted.get("blocked_urls", []))
    keys.extend(key for key in originals if key not in returned and key not in blocked)
    if surface=="music" and str(trusted.get("active_query") or "").strip():
        keys=native_music_query_order(keys,originals,str(trusted["active_query"]))
    return [originals[key] for key in keys]


def rank_live_candidates(candidates, profile=None, *, interaction_catalogue=None):
    """Transfer genuine prior video interests into the Live baseline.

    These are ranking-only copies, never stored or counted as Live engagement.
    Reuse only verified video events, preserving explicit negative reactions.
    """
    source = dict(profile or {})
    trusted = interaction_catalogue or {}
    events = []
    for event in (source.get("events") or [])[-500:]:
        record = trusted.get(str(event.get("contentId") or ""))
        if not record or record.get("mediaType") != "video":
            continue
        if event.get("surface") not in {"home", "shorts", "creator", "topic", "search", "live"}:
            continue
        events.append(dict(event, surface="live"))
    source["events"] = events
    source.pop("feedback_events", None)
    ranked = rank_feed_candidates(candidates, source, surface="live",
        eligibility_filtered=True, interaction_catalogue=trusted)
    # The shared engine suppresses recently exposed or blocked identities.
    # SQL already enforces current blocks/feedback. Restore omitted eligible
    # candidates at the tail rather than consume them invisibly on a page.
    seen = {item["contentId"] for item in ranked}
    return ranked + [item for item in candidates if item["contentId"] not in seen]


def rank_provider_candidates(candidates, profile=None, *, surface="home",
                             query="", interaction_catalogue=None):
    """Rank already-validated external metadata using the existing engine.

    Provider identities never become native content IDs or playback grants.
    A creator display-name match is not evidence of a native follow relationship.
    Ranking cannot consume eligible rows or change a provider cursor.
    """
    if surface not in {"home", "music", "live"}:
        raise ValueError("unsupported provider ranking surface")
    originals, prepared = {}, []
    for row in candidates:
        if (not isinstance(row, dict) or row.get("playbackPolicy") != "source_page_only"
                or row.get("licenseVerified") is not False
                or row.get("provider") not in {"peertube", "openverse"}):
            raise ValueError("validated provider metadata required")
        identity = str(row.get("id") or "")
        provider = row["provider"]
        if not identity.startswith(provider + ":") or not row.get("sourcePage"):
            raise ValueError("invalid provider identity")
        media = row.get("mediaType")
        if media not in {"audio", "video"}:
            raise ValueError("unsupported provider media")
        if surface == "music" and media != "audio":
            raise ValueError("non-audio candidate in music")
        if surface == "live" and (media != "video" or row.get("liveState") not in {"live", "upcoming"}):
            raise ValueError("non-live candidate in live")
        key = "external-provider:" + identity
        if key in originals:
            continue
        originals[key] = row
        prepared.append({
            "url": key,
            "title": str(row.get("title") or "")[:300],
            "uploader": str(row.get("creator") or "")[:200],
            "platform": provider,
            "channel_url": row.get("creatorUrl") or "",
            "channel_id": row.get("creatorId") or "",
            "media_type": media,
            "category": "music" if media == "audio" else "",
            "duration": max(0, engine._safe_int(row.get("durationMs")) // 1000),
        })
    trusted = adapt_profile(profile, interaction_catalogue)
    trusted["active_query"] = str(query or "")[:100]
    # Native creator IDs and display names are not verified external identities.
    for key in ("followed_creators", "followed_creator_ids", "followed_creator_keys", "creator_affinity"):
        trusted.pop(key, None)
    ranked = engine.rank_candidates(prepared, trusted, surface=surface)
    output = [originals[item["url"]] for item in ranked if item.get("url") in originals]
    returned = {row["id"] for row in output}
    # Keep pagination complete even if a future ranker suppresses candidates.
    output.extend(row for row in originals.values() if row["id"] not in returned)
    return output


def joint_discovery_order(native, external, profile=None, *, query="", interaction_catalogue=None):
    """Rank scoped native audio and external metadata in a single engine call."""
    prepared, refs = [], {}
    for row in native:
        if row.get("sourceType") != "catalogue_asset" or row.get("mediaType") != "audio":
            raise ValueError("expected eligible native audio")
        item = adapt_candidate(row)
        refs[item["url"]] = {"kind":"native", "id":row["contentId"]}
        prepared.append(item)
    for row in external:
        if row.get("playbackPolicy") != "source_page_only" or row.get("licenseVerified") is not False:
            raise ValueError("expected scoped provider metadata")
        provider, identity = row["provider"], row["id"]
        if provider not in {"peertube","openverse"} or not identity.startswith(provider + ":"):
            raise ValueError("invalid provider identity")
        key = "external-provider:" + identity
        if key in refs:
            continue
        refs[key] = {"kind":"external", "id":identity, "laneKey":row["laneKey"]}
        prepared.append({"url":key,"title":str(row.get("title") or "")[:300],
            "uploader":str(row.get("creator") or "")[:200],"platform":provider,
            "channel_url":row.get("creatorUrl") or "","channel_id":row.get("creatorId") or "",
            "media_type":row["mediaType"],"duration":max(0,engine._safe_int(row.get("durationMs"))//1000)})
    trusted = adapt_profile(profile, interaction_catalogue)
    trusted["active_query"] = query
    # Avoid treating an external display name as a verified native follow.
    trusted.pop("followed_creators", None)
    ranked = engine.rank_candidates(prepared, trusted, surface="home")
    keys = list(dict.fromkeys(item["url"] for item in ranked if item["url"] in refs))
    # The native repository has already applied visibility and feedback gates.
    # No candidate is silently consumed by optional ordering.
    keys.extend(key for key in refs if key not in keys)
    return [refs[key] for key in keys]
