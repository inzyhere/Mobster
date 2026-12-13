"""Internal, opt-in item-to-item collaborative recommendation primitives.

Never use private recommendation-sync snapshots as input. The caller must
supply separately consented contributors and currently eligible public
catalogue IDs from trusted server records. This module performs no collection,
storage or publication; thresholds are suppression, not differential privacy.
"""
from collections import Counter
from itertools import combinations
from math import sqrt, isfinite

MIN_CONTRIBUTORS = 20
MAX_ITEMS_PER_CONTRIBUTOR = 20
MAX_NEIGHBORS = 20
MAX_SEEDS = 5
MAX_BOOST = .35


def build_neighbors(contributions, *, consented_accounts, public_ids):
    """Build a bounded-support, aggregate item similarity snapshot.

    Each contributor supplies an ordered list of positively selected public
    content IDs (most recent first). Duplicate accounts and items cannot
    increase support. No contributor identity is returned.
    """
    items = Counter()
    pairs = Counter()
    seen_accounts = set()
    for account, selected in contributions:
        if account not in consented_accounts or account in seen_accounts:
            continue
        seen_accounts.add(account)
        if not isinstance(selected, (list, tuple)):
            continue
        distinct = list(dict.fromkeys(
            item for item in selected if isinstance(item, str) and item in public_ids
        ))[:MAX_ITEMS_PER_CONTRIBUTOR]
        items.update(distinct)
        pairs.update(combinations(sorted(distinct), 2))
    graph = {}
    for (left, right), support in pairs.items():
        if support < MIN_CONTRIBUTORS:
            continue
        similarity = support / sqrt(items[left] * items[right])
        # Shrink small cohorts toward zero. Do not expose exact counts.
        similarity *= support / (support + MIN_CONTRIBUTORS)
        graph.setdefault(left, []).append((right, similarity))
        graph.setdefault(right, []).append((left, similarity))
    return {item: tuple(sorted(neighbors, key=lambda row: (-row[1], row[0]))[:MAX_NEIGHBORS])
            for item, neighbors in graph.items()}


def candidate_boosts(neighbors, seeds, *, eligible_ids):
    """Return only eligible candidate boosts; never expose the graph via API."""
    anchors = list(dict.fromkeys(seed for seed in seeds if isinstance(seed, str)))[:MAX_SEEDS]
    anchor_set = set(anchors)
    scores = {}
    for index, anchor in enumerate(anchors):
        for candidate, similarity in neighbors.get(anchor, ()):
            if candidate in anchor_set or candidate not in eligible_ids:
                continue
            if not isinstance(similarity, (float, int)) or not isfinite(similarity):
                continue
            boost = MAX_BOOST * max(0., min(1., similarity)) / (1. + index * .25)
            scores[candidate] = max(scores.get(candidate, 0.), boost)
    return scores
