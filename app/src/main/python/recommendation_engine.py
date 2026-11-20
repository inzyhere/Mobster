"""On-device candidate ranking for Mobster's mixed-platform feeds.

This is a transparent, deterministic baseline inspired by published recommender
principles: relevance, freshness, novelty and source diversity. It is not a
replica of YouTube's private model and does not pretend search results contain
engagement metrics they do not expose.
"""
import math
import re
from collections import Counter
from datetime import datetime, timezone


STOP = {
    "the", "and", "for", "with", "from", "this", "that", "you", "your",
    "are", "was", "how", "what", "why", "video", "videos", "official",
    "short", "shorts", "reel", "reels", "new", "best", "top", "full",
}


def _tokens(value):
    return [t for t in re.findall(r"[a-z0-9]{3,}", str(value or "").lower())
            if t not in STOP]


def _safe_int(value, default=0):
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default


def rank_candidates(videos, profile=None, surface="home"):
    """Rank candidates using available local implicit feedback and exploration.

    profile keys: watched_titles, searched_queries, liked_titles,
    disliked_titles, skipped_titles. Missing data is treated as unknown,
    never as a negative signal.
    """
    profile = profile or {}
    watched = Counter(t for title in profile.get("watched_titles", []) for t in _tokens(title))
    searched = Counter(t for query in profile.get("searched_queries", []) for t in _tokens(query))
    liked = Counter(t for title in profile.get("liked_titles", []) for t in _tokens(title))
    saved = Counter(t for title in profile.get("saved_titles", []) for t in _tokens(title))
    disliked = Counter(t for title in profile.get("disliked_titles", []) for t in _tokens(title))
    skipped = Counter(t for title in profile.get("skipped_titles", []) for t in _tokens(title))
    youtube_liked = Counter(t for title in profile.get("youtube_liked_titles", []) for t in _tokens(title))
    youtube_subscribed = [set(_tokens(name)) for name in profile.get("youtube_subscribed_channels", [])]
    youtube_liked_channels = [set(_tokens(name)) for name in profile.get("youtube_liked_channels", [])]
    creator_affinity = profile.get("creator_affinity", {}) or {}
    topic_affinity = profile.get("topic_affinity", {}) or {}
    seen_urls = set(profile.get("seen_urls", []))
    blocked_urls = set(profile.get("blocked_urls", []))
    now = datetime.now(timezone.utc)

    scored = []
    for index, item in enumerate(videos):
        if str(item.get("url") or "") in blocked_urls:
            continue
        title_tokens = set(_tokens(item.get("title", "")))
        creator_tokens = set(_tokens(item.get("uploader", "")))
        creator = str(item.get("uploader") or "")
        topic = str(item.get("category") or item.get("topic") or "")
        positive = sum(watched[t] * 0.9 + searched[t] * 0.45 + liked[t] * 2.2
                       for t in title_tokens)
        # YouTube account likes and subscriptions are explicit preference signals.
        # Apply them to every platform rather than restricting recommendations to YouTube.
        positive += sum(youtube_liked[t] * 2.6 for t in title_tokens)
        positive += sum(saved[t] * 1.5 for t in title_tokens)
        if creator_tokens:
            if any(creator_tokens & channel_tokens for channel_tokens in youtube_subscribed):
                positive += 3.2
            if any(creator_tokens & channel_tokens for channel_tokens in youtube_liked_channels):
                positive += 2.0
        positive += max(-5, min(8, _safe_int(creator_affinity.get(creator, 0))))
        positive += max(-5, min(8, _safe_int(topic_affinity.get(topic, 0))))
        positive += sum(max(-3, min(4, _safe_int(weight))) for name, weight in topic_affinity.items()
                        if set(_tokens(name)) & title_tokens)
        negative = sum(disliked[t] * 2.8 + skipped[t] * 1.1
                       for t in title_tokens)
        novelty = 0.0 if item.get("url") in seen_urls else 0.65
        freshness = 0.0
        try:
            views = max(0, _safe_int(item.get("view_count")))
            popularity = min(0.8, math.log1p(views) / 40.0)
        except (TypeError, ValueError):
            popularity = 0.0
        date_value = item.get("upload_date")
        if date_value:
            try:
                uploaded = datetime.strptime(str(date_value), "%Y%m%d").replace(tzinfo=timezone.utc)
                age_days = max(0.0, (now - uploaded).total_seconds() / 86400.0)
                freshness = math.exp(-age_days / 30.0) * 0.35
            except (TypeError, ValueError):
                pass
        # Exploration prevents a narrow title-match loop for new users.
        exploration = 0.35 / (1.0 + positive)
        surface_bias = 0.2 if surface == "shorts" and 0 < _safe_int(item.get("duration")) <= 180 else 0.0
        score = positive - negative + novelty + freshness + popularity + exploration + surface_bias
        scored.append((score, index, item))

    # Greedy reranking penalises consecutive items from the same platform.
    remaining = sorted(scored, key=lambda row: row[0], reverse=True)
    ranked, platform_counts = [], Counter()
    while remaining:
        best_position, best_value = 0, float("-inf")
        for position, (score, _, item) in enumerate(remaining[:12]):
            platform = item.get("platform", "Web video")
            adjusted = score - platform_counts[platform] * 0.55
            if adjusted > best_value:
                best_position, best_value = position, adjusted
        _, _, chosen = remaining.pop(best_position)
        ranked.append(chosen)
        platform_counts[chosen.get("platform", "Web video")] += 1
    return ranked
