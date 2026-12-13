"""Experimental on-device two-tower retrieval with a chronological promotion gate.

A tiny trainable tanh projection for history and a separate trainable projection
for item features. No pretrained language model, remote training, or shared data.
"""
import hashlib
import math
import random
from functools import lru_cache

DIM = 96
LATENT = 12
MAX_EVENTS = 80
MIN_TRAIN = 20
HOLDOUT = 8
EPOCHS = 3
LR = .035


def _hash(key):
    digest = hashlib.blake2s(key.encode("utf-8"), digest_size=4).digest()
    number = int.from_bytes(digest, "big")
    return number % DIM, (1. if number & 256 else -1.)


def _normalize(values):
    norm = math.sqrt(sum(v * v for v in values.values()))
    return tuple(sorted((k, v / norm) for k, v in values.items() if v)) if norm else ()


def features(item, tokenize, concepts):
    text = " ".join(str(item.get(k) or "") for k in ("title", "category", "topic"))[:1600]
    terms = list(dict.fromkeys(tokenize(text)))[:24]
    labels = list(dict.fromkeys(concepts(" ".join(terms))))[:8]
    values = {}
    for key, value in [("word:" + t, 1.) for t in terms] + [("concept:" + t, 2.) for t in labels]:
        index, sign = _hash(key)
        values[index] = values.get(index, 0.) + sign * value
    return _normalize(values)


def _history(rows):
    values = {}
    recent = rows[-24:]
    for index, (vector, label) in enumerate(recent):
        weight = (.3 + .7 * (index + 1) / max(1, len(recent))) * label
        for key, value in vector:
            values[key] = values.get(key, 0.) + value * weight
    return _normalize(values)


def _project(weights, vector):
    return [math.tanh(sum(row[key] * value for key, value in vector)) for row in weights]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _prob(score):
    return 1. / (1. + math.exp(-max(-15., min(15., score))))


def _loss(p, target):
    return -math.log(max(1e-7, p if target else 1. - p))


def _baseline(history, item):
    lookup = dict(history)
    return _prob(2. * sum(lookup.get(key, 0.) * value for key, value in item))


def _both_classes(rows):
    return {label for _, label in rows} == {-1, 1}


@lru_cache(maxsize=4)
def _fit(rows):
    # Cache only bounded hashed features, never account IDs, URLs or titles.
    if len(rows) < MIN_TRAIN + HOLDOUT:
        return None
    train, validation = rows[:-HOLDOUT], rows[-HOLDOUT:]
    if not _both_classes(train) or not _both_classes(validation):
        return None
    rng = random.Random(17)
    user = [[rng.uniform(-.12, .12) for _ in range(DIM)] for _ in range(LATENT)]
    item = [[rng.uniform(-.12, .12) for _ in range(DIM)] for _ in range(LATENT)]
    samples = [(_history(train[:i]), vector, label)
               for i, (vector, label) in enumerate(train) if i >= 3]
    for _ in range(EPOCHS):
        for history, vector, label in samples:
            if not history:
                continue
            u, v = _project(user, history), _project(item, vector)
            error = (_prob(_dot(u, v) * 3.) - float(label > 0)) * 3.
            for j in range(LATENT):
                du = error * v[j] * (1. - u[j] * u[j])
                dv = error * u[j] * (1. - v[j] * v[j])
                for k, value in history:
                    user[j][k] -= LR * (du * value + .002 * user[j][k])
                for k, value in vector:
                    item[j][k] -= LR * (dv * value + .002 * item[j][k])
    # Freeze weights for evaluation. Each target is scored using only earlier
    # events, and becomes available to the history encoder only after scoring.
    prefix = list(train)
    neural_loss = baseline_loss = 0.
    for vector, label in validation:
        history = _history(prefix)
        neural_loss += _loss(_prob(3. * _dot(_project(user, history), _project(item, vector))), label > 0)
        baseline_loss += _loss(_baseline(history, vector), label > 0)
        prefix.append((vector, label))
    if neural_loss >= baseline_loss * .98 or neural_loss >= HOLDOUT * math.log(2.):
        return None
    return tuple(tuple(row) for row in user), tuple(tuple(row) for row in item)


def prepare(examples, tokenize, concepts):
    rows = []
    for item, label, weight in list(examples)[-MAX_EVENTS:]:
        if label not in (-1, 1) or weight < .2:
            continue
        vector = features(item, tokenize, concepts)
        if vector:
            rows.append((vector, label))
    rows = tuple(rows)
    model = _fit(rows)
    if model is None:
        return None
    user, item = model
    return _project(user, _history(rows)), item


def score(item, model, tokenize, concepts):
    if model is None:
        return 0.
    vector = features(item, tokenize, concepts)
    if not vector:
        return 0.
    user, weights = model
    return max(-1., min(1., 2. * (_prob(3. * _dot(user, _project(weights, vector))) - .5)))
