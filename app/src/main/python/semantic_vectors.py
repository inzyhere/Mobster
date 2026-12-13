"""Small sparse concept vectors for local retrieval and ranking.

This is a deterministic lexical + curated-concept encoder, not a pretrained
language model. It needs no network, model weights, or account credentials.
"""
import math
from collections import Counter

MAX_TERMS = 32
MAX_EXAMPLES = 180
MAX_CONCEPTS = 12


def encode(text, tokenize, concepts):
    terms = list(dict.fromkeys(tokenize(str(text or "")[:1600])))[:MAX_TERMS]
    labels = list(dict.fromkeys(concepts(" ".join(terms))))[:MAX_CONCEPTS]
    vector = {"word:" + term: 1.0 for term in terms}
    vector.update({"concept:" + label: 2.5 for label in labels})
    norm = math.sqrt(sum(value * value for value in vector.values()))
    return {key: value / norm for key, value in vector.items()} if norm else {}


def cosine(left, right):
    if len(left) > len(right):
        left, right = right, left
    return max(0.0, min(1.0, sum(value * right.get(key, 0.0)
                                  for key, value in left.items())))


def item_vector(item, tokenize, concepts):
    return encode(" ".join(str(item.get(key) or "") for key in
                           ("title", "category", "topic")), tokenize, concepts)


def build_interest(examples, tokenize, concepts):
    """Retain distinct interests instead of averaging all history into one vector."""
    positive, negative = [], []
    for item, label, weight in list(examples)[-MAX_EXAMPLES:]:
        vector = item_vector(item, tokenize, concepts)
        if not vector or weight <= 0:
            continue
        target = positive if label > 0 else negative
        target.append((vector, min(4.0, float(weight))))
    return positive, negative


def _match_strength(vector, examples):
    # Take the strongest distinct matching experiences; no single repeated
    # progress checkpoint can inflate this (the caller collapses by media ID).
    matches = sorted((cosine(vector, other) * min(1.0, weight / 2.0)
                      for other, weight in examples), reverse=True)[:3]
    if not matches:
        return 0.0
    return min(1.0, matches[0] * .75 + sum(matches) / 3.0 * .25)


def affinity(vector, interests):
    positive, negative = interests
    return max(-1.0, min(1.0, _match_strength(vector, positive)
                         - 1.15 * _match_strength(vector, negative)))


def retrieve_topics(labels, interests, tokenize, concepts, limit=5):
    """Nearest neighbors in a finite, approved public topic catalogue."""
    if not interests[0]:
        return []
    ranked = []
    for index, label in enumerate(labels):
        score = affinity(encode(label, tokenize, concepts), interests)
        if score >= .15:
            ranked.append((score, index, label))
    ranked.sort(key=lambda row: (-row[0], row[1]))
    return [label for _, _, label in ranked[:max(0, min(10, int(limit)))]]


def semantic_overlap(left, right):
    """Concept overlap for a bounded diversity penalty; ignore raw word overlap."""
    a = {key for key in left if key.startswith("concept:")}
    b = {key for key in right if key.startswith("concept:")}
    return len(a & b) / len(a | b) if a and b else 0.0
