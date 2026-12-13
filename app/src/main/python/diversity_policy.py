"""Bounded, deterministic feed exploration and redundancy control.

This policy operates only on already eligible candidates. It never retrieves
content, overrides a block, or treats missing feedback as a negative outcome.
"""
from collections import deque

LOOKAHEAD = 24
RECENT_WINDOW = 8
EXPLORE_EVERY = 5
MAX_SCORE_GAP = 2.0


def tokens_for(item, tokenize):
    title = frozenset(tokenize(item.get("title"))[:24])
    topic = frozenset(tokenize(item.get("category") or item.get("topic"))[:12])
    return title, topic


def _jaccard(a, b):
    return len(a & b) / len(a | b) if a and b else 0.


class DiversityPolicy:
    def __init__(self, *, tokenize, surface, query, positive=(), negative=(),
                 seen=(), strength=.65, adaptive_bonus=None):
        self.enabled = surface in {"home", "shorts", "music"} and not str(query or "").strip()
        self.explore = self.enabled and strength > 0
        self.tokenize = tokenize
        self.adaptive_bonus = adaptive_bonus
        self.positive = set(positive)
        self.negative = set(negative)
        self.seen = set(seen)
        self.recent = deque(maxlen=RECENT_WINDOW)
        self.metadata = {}

    def _metadata(self, item):
        identity = id(item)
        if identity not in self.metadata:
            title, topic = tokens_for(item, self.tokenize)
            # Prefer stable provider-specific creator IDs to display names.
            creator = str(item.get("channel_id") or item.get("creator_id")
                          or item.get("channel_url") or item.get("uploader") or "").casefold()
            platform = str(item.get("platform") or "").casefold()
            self.metadata[identity] = (title, topic, (platform, creator) if creator else None)
        return self.metadata[identity]

    def redundancy(self, item):
        if not self.enabled or not self.recent:
            return 0.
        title, topic, _ = self._metadata(item)
        similarity = max(max(_jaccard(title, old_title), .7 * _jaccard(topic, old_topic))
                         for old_title, old_topic, _ in self.recent)
        return .45 * similarity

    def choose(self, remaining, baseline_index, position):
        """Reserve an occasional opportunity, only when a safe near-tie exists.

        Scores are in the current ranker's units, not probabilities.
        No fixed quota is forced if the available pool is narrow.
        """
        if not self.explore or not position or (position + 1) % EXPLORE_EVERY:
            return baseline_index
        if len(remaining) < 3:
            return baseline_index
        reference = remaining[baseline_index][0]
        recent_creators = {creator for _, _, creator in self.recent if creator}
        best_index, best_value = baseline_index, None
        for index, (score, _, item) in enumerate(remaining[:LOOKAHEAD]):
            if score < reference - MAX_SCORE_GAP:
                continue
            url = str(item.get("url") or "")
            if not url or url in self.seen:
                continue
            title, topic, creator = self._metadata(item)
            terms = title | topic
            if not terms or terms & self.negative:
                continue
            # Do not explore another copy of the same topic or creator.
            if any(_jaccard(title, old_title) >= .5 or
                   _jaccard(topic, old_topic) >= .5
                   for old_title, old_topic, _ in self.recent):
                continue
            if creator and creator in recent_creators:
                continue
            familiarity = len(terms & self.positive) / len(terms)
            bonus = self.adaptive_bonus(item) if self.adaptive_bonus is not None else 0.
            value = score - familiarity - self.redundancy(item) + bonus
            if best_value is None or value > best_value:
                best_index, best_value = index, value
        return best_index

    def record(self, item):
        if self.enabled:
            self.recent.append(self._metadata(item))
            self.seen.add(str(item.get("url") or ""))
