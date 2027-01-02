"""Optional native public catalogue ANN retrieval; no live feed activation.

The caller owns the transaction and must explicitly provision the optional
schema. Vectors are deterministic hashed lexical features, not a pretrained
semantic model. Only public catalogue titles are indexed; no user vectors
or histories are persisted.
"""
import hashlib
import math
import unicodedata
import uuid
from collections import Counter

DIM = 128
MAX_BATCH = 200
MAX_RECALL = 80
MAX_INTEREST_QUERIES = 3
INTEREST_CLUSTER_SIMILARITY = .45
MIN_RECALL_SIMILARITY = .20
STOP = {"the", "and", "for", "with", "this", "that", "video", "videos",
        "official", "shorts", "from", "your", "you"}


def encode_title(title):
    words = []
    current = []
    for char in unicodedata.normalize("NFKC", str(title or "")[:300]).casefold():
        category = unicodedata.category(char)[0]
        if category in ("L", "N") or (category == "M" and current):
            current.append(char)
        elif current:
            words.append("".join(current))
            current = []
    if current:
        words.append("".join(current))
    words = [word for word in words if len(word) >= 2 and word not in STOP][:48]
    features = Counter("w:" + word for word in words)
    features.update("b:" + a + ":" + b for a, b in zip(words, words[1:]))
    vector = [0.] * DIM
    for feature, count in features.items():
        number = int.from_bytes(hashlib.blake2s(feature.encode("utf-8"), digest_size=4).digest(), "big")
        vector[number % DIM] += (1. if number & 256 else -1.) * (1. + math.log(count))
    return normalize(vector)


def normalize(vector):
    norm = math.sqrt(sum(value * value for value in vector))
    return tuple(value / norm for value in vector) if norm else None


def vector_literal(vector):
    if len(vector) != DIM or any(not math.isfinite(value) for value in vector):
        raise ValueError("invalid vector")
    if not any(vector):
        raise ValueError("zero vector")
    return "[" + ",".join(format(value, ".9g") for value in vector) + "]"


def query_vector(examples):
    """Create an ephemeral query from trusted, already-authorized feedback rows.

    Each example is (canonical title, signed weight). No user identifier,
    private search string or account history is written to the index.
    """
    values = [0.] * DIM
    has_positive = False
    for title, weight in list(examples)[-30:]:
        if not isinstance(weight, (float, int)) or not math.isfinite(weight):
            continue
        vector = encode_title(title)
        if vector is not None:
            has_positive |= weight > 0
            for index, value in enumerate(vector):
                values[index] += max(-2., min(2., weight)) * value
    return normalize(values) if has_positive else None


def interest_query_vectors(examples):
    """Keep distinct recent positive interests in up to three query vectors.

    Reuse the v1 title encoder; no index rebuild, new table or persistent user
    embeddings. Negative examples only attenuate related positive clusters,
    never create a standalone retrieval direction. Thresholds are provisional
    and require recall-quality calibration before enabling ANN.
    """
    encoded = []
    for title, weight in list(examples)[-30:]:
        if not isinstance(weight, (int, float)) or not math.isfinite(weight) or weight == 0:
            continue
        vector = encode_title(title)
        if vector is not None:
            encoded.append((vector, min(2., abs(weight)), weight > 0))
    clusters = []
    for vector, weight, positive in reversed(encoded):
        if not positive:
            continue
        similarities = [sum(a*b for a,b in zip(vector, center)) for center, _ in clusters]
        best = max(range(len(similarities)), key=similarities.__getitem__) if similarities else None
        if best is not None and similarities[best] >= INTEREST_CLUSTER_SIMILARITY:
            center, total = clusters[best]
            merged = normalize([a*total+b*weight for a,b in zip(center,vector)])
            if merged is not None:
                clusters[best] = (merged, total+weight)
        elif len(clusters) < MAX_INTEREST_QUERIES:
            clusters.append((vector, weight))
    output = []
    for center, total in clusters:
        opposition = sum(weight*max(0.,sum(a*b for a,b in zip(center,vector)))
                         for vector,weight,positive in encoded if not positive
                         and sum(a*b for a,b in zip(center,vector)) >= INTEREST_CLUSTER_SIMILARITY)
        if opposition >= total:
            continue
        # Preserve the positive cluster direction rather than subtracting
        # negatives into an unrelated direction in the lexical space.
        output.append(center)
    return output


# This path is intentionally stricter than the native mixed social feed.
# Social posts, follower-only content and unresolved rights never enter ANN.
_PUBLIC = """
    c.source_type = 'catalogue_asset' AND c.visibility = 'public' AND c.post_job IS NULL
    AND c.publication_state = 'published' AND c.rights_state = 'cleared'
    AND c.moderation_state = 'approved' AND c.safety_state = 'clean'
    AND c.availability_state = 'available' AND c.deleted_at IS NULL
    AND c.media_type IN ('video','audio') AND a.account_status = 'active'
"""


# Use the same account eligibility contract for every optional catalogue lane.
_ACCOUNT_ELIGIBILITY = """
              AND (%s::uuid IS NULL OR NOT EXISTS (
                  SELECT 1 FROM account_block b
                  WHERE (b.blocker_account_id = %s::uuid
                         AND b.blocked_account_id = c.creator_account_id)
                     OR (b.blocker_account_id = c.creator_account_id
                         AND b.blocked_account_id = %s::uuid)))
              AND (%s::uuid IS NULL OR NOT EXISTS (
                  SELECT 1 FROM feed_item_feedback f
                  WHERE f.account_id = %s::uuid AND f.content_id = c.content_id
                    AND f.is_active = TRUE
                    AND f.feedback_type IN ('dislike','not_interested')))
"""


def account_filter_params(account_id):
    owner = str(uuid.UUID(str(account_id))) if account_id else None
    return (owner,) * 5


def refresh_batch(connection, *, limit=100, after_id=None):
    """Index one bounded keyset batch. Recheck on write and never commit here.

    Repeat full passes from the beginning to repair metadata changes and
    remove stale rows. The caller schedules passes only after schema approval.
    """
    limit = max(1, min(MAX_BATCH, int(limit)))
    after_id = str(uuid.UUID(str(after_id))) if after_id else None
    with connection.cursor() as cur:
        cur.execute("""
            SELECT c.content_id, c.title, c.updated_at
            FROM content_item c JOIN fluxhub_account a
                ON a.account_id = c.creator_account_id
            LEFT JOIN mobster_content_vector_v1 v ON v.content_id = c.content_id
            WHERE """ + _PUBLIC + """
              AND (%s::uuid IS NULL OR c.content_id > %s::uuid)
              AND (v.content_id IS NULL OR v.source_updated_at <> c.updated_at)
            ORDER BY c.content_id LIMIT %s
        """, (after_id, after_id, limit))
        rows = cur.fetchall()
        written = 0
        for key, title, updated_at in rows:
            vector = encode_title(title)
            if vector is None:
                continue
            cur.execute("""
                INSERT INTO mobster_content_vector_v1
                    (content_id, source_updated_at, embedding)
                SELECT c.content_id, c.updated_at, %s::vector
                FROM content_item c JOIN fluxhub_account a
                    ON a.account_id = c.creator_account_id
                WHERE c.content_id = %s::uuid AND c.updated_at = %s
                  AND """ + _PUBLIC + """
                ON CONFLICT (content_id) DO UPDATE
                  SET source_updated_at = EXCLUDED.source_updated_at,
                      embedding = EXCLUDED.embedding, indexed_at = now()
                  WHERE mobster_content_vector_v1.source_updated_at <= EXCLUDED.source_updated_at
            """, (vector_literal(vector), key, updated_at))
            written += max(0, cur.rowcount)
    return {"scanned": len(rows), "written": written,
            "nextAfterId": str(rows[-1][0]) if len(rows) == limit else None}


def prune_batch(connection, *, limit=100):
    """Remove stale or newly ineligible vectors in bounded transactions."""
    limit = max(1, min(MAX_BATCH, int(limit)))
    with connection.cursor() as cur:
        cur.execute("""
            DELETE FROM mobster_content_vector_v1 v WHERE v.content_id IN (
                SELECT stale.content_id FROM mobster_content_vector_v1 stale
                WHERE NOT EXISTS (
                    SELECT 1 FROM content_item c JOIN fluxhub_account a
                        ON a.account_id = c.creator_account_id
                    WHERE c.content_id = stale.content_id
                      AND c.updated_at = stale.source_updated_at AND """ + _PUBLIC + """
                ) ORDER BY stale.content_id LIMIT %s
            )
        """, (limit,))
        return max(0, cur.rowcount)


def recall_ids(connection, vector, *, surface="home", account_id=None, limit=40):
    """Return internal candidate IDs only; always recheck live eligibility.

    Do not serve these as feed items: the full repository eligibility and
    cursor/dedup policy must run before delivery. Optional first-window use only.
    """
    if surface not in {"home", "shorts", "music"}:
        raise ValueError("unsupported ANN surface")
    if vector is None:
        return []
    limit = max(1, min(MAX_RECALL, int(limit)))
    with connection.cursor() as cur:
        cur.execute("""
            SELECT c.content_id
            FROM mobster_content_vector_v1 v
            JOIN content_item c ON c.content_id = v.content_id
            JOIN fluxhub_account a ON a.account_id = c.creator_account_id
            WHERE """ + _PUBLIC + """
              AND v.source_updated_at = c.updated_at
              AND (%s <> 'shorts' OR (c.media_type = 'video' AND c.is_short))
              AND (%s <> 'music' OR c.media_type = 'audio')
              """ + _ACCOUNT_ELIGIBILITY + """
              AND (v.embedding <=> %s::vector) <= %s
            ORDER BY v.embedding <=> %s::vector LIMIT %s
        """, (surface, surface, *account_filter_params(account_id),
              vector_literal(vector), 1. - MIN_RECALL_SIMILARITY, vector_literal(vector), limit))
        return [str(row[0]) for row in cur.fetchall()]
