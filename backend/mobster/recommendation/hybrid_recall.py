"""Bounded first-window hybrid recall. Never returns delivery metadata."""
from collections import Counter
from . import engine, vector_index, community_affinity
from .service import adapt_profile, stable_identity_key

MAX_SUPPLEMENT = 12


def blend_lanes(lanes, *, excluded=(), limit=MAX_SUPPLEMENT):
    """Round-robin lanes so no single retriever consumes the entire supplement."""
    limit = max(0, min(MAX_SUPPLEMENT, int(limit)))
    seen = set(excluded)
    output = []
    streams = [iter(lane) for lane in lanes]
    while streams and len(output) < limit:
        active = []
        for stream in streams:
            for key in stream:
                if key not in seen:
                    seen.add(key)
                    output.append(key)
                    active.append(stream)
                    break
            if len(output) >= limit:
                break
        streams = active
    return output


def topic_ids(connection, labels, *, surface, limit=24):
    """Retrieve strict public catalogue candidates via existing topic indexes."""
    if not labels:
        return []
    with connection.cursor() as cur:
        cur.execute("""
            SELECT c.content_id
            FROM content_topic t
            JOIN content_item_topic ct ON ct.topic_id = t.topic_id
            JOIN content_item c ON c.content_id = ct.content_id
            JOIN fluxhub_account a ON a.account_id = c.creator_account_id
            WHERE t.canonical_keyword = ANY(%s::text[])
              AND """ + vector_index._PUBLIC + """
              AND (%s <> 'shorts' OR (c.media_type = 'video' AND c.is_short))
              AND (%s <> 'music' OR c.media_type = 'audio')
            GROUP BY c.content_id
            ORDER BY count(DISTINCT t.topic_id) DESC, c.published_at DESC, c.content_id DESC
            LIMIT %s
        """, (list(labels)[:5], surface, surface, min(24, max(1, int(limit)))))
        return [str(row[0]) for row in cur.fetchall()]


def recall(connection, profile, catalogue, *, surface, account_id, excluded,
           use_ann=False, community_neighbors=None, current_public_ids=None):
    """Trusted inputs only. The feed repository must rehydrate all returned IDs."""
    trusted = adapt_profile(profile, catalogue)
    if engine._safe_float(trusted.get("personalization_strength", .65), .65) <= 0:
        return []
    examples = engine._event_examples(trusted, surface)
    blocked = set(trusted.get("blocked_urls", []))
    examples = [(item, label, weight) for item, label, weight in examples
                if item.get("url") not in blocked]
    by_key = {stable_identity_key(key): (str(key), row) for key, row in catalogue.items()}
    titles, topics = [], Counter()
    seeds = []
    for item, label, weight in reversed(examples):
        content_id, record = by_key.get(item.get("url"), (None, {}))
        if record.get("mediaType") not in {"video", "audio"}:
            continue
        titles.append((record.get("title", ""), label * weight))
        for topic in (record.get("topicNames") or [])[:10]:
            if isinstance(topic, str) and topic.strip():
                topics[topic.strip()] += label * weight
        if label > 0 and content_id:
            seeds.append(content_id)
    labels = [key for key, score in topics.most_common(5) if score > 0]
    topic_lane = topic_ids(connection, labels, surface=surface)
    ann_lane = []
    if use_ann:
        # Keep newest examples nearest the end for the bounded query encoder.
        query = vector_index.query_vector(list(reversed(titles)))
        ann_lane = vector_index.recall_ids(connection, query, surface=surface, account_id=account_id, limit=24)
    community_lane = []
    if community_neighbors and current_public_ids:
        boosts = community_affinity.candidate_boosts(community_neighbors,
            [key for key in seeds if key in current_public_ids], eligible_ids=current_public_ids)
        community_lane = sorted(boosts, key=lambda key: (-boosts[key], key))
    return blend_lanes((topic_lane, ann_lane, community_lane), excluded=excluded)
