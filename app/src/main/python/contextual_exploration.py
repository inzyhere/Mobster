"""Contextual beta-UCB exploration from observed feedback.

The arms are bounded lexical topic features, conditioned on the user's current
surface. Rewards are weak labels from the existing collapsed engagement
examples, not causal exploration outcomes. No exposure propensities are
available yet; this is a bandit-style heuristic, not unbiased online learning.
"""
import math
from collections import defaultdict

MAX_EXAMPLES = 180
MAX_TERMS = 12
MAX_BONUS = .6


def _terms(item, tokenize):
    topic = list(dict.fromkeys(tokenize(item.get("category") or item.get("topic"))))[:6]
    title = list(dict.fromkeys(tokenize(item.get("title"))))[:MAX_TERMS]
    return list(dict.fromkeys(topic + title))[:MAX_TERMS]


def build(examples, tokenize):
    """One bounded reward per already-collapsed media example.

    Positive and negative observations update separate beta counts. Missing
    engagement contributes nothing; old evidence is discounted by the caller.
    """
    arms = defaultdict(lambda: [0., 0.])
    for item, label, weight in examples[-MAX_EXAMPLES:]:
        if label not in (-1, 1) or not isinstance(weight, (int, float)) or not math.isfinite(weight):
            continue
        terms = _terms(item, tokenize)
        if not terms or weight <= 0:
            continue
        evidence = min(1., weight / 2.) / math.sqrt(len(terms))
        for term in terms:
            arms[term][0 if label > 0 else 1] += evidence
    return dict(arms)


def bonus(item, arms, tokenize):
    """Bounded posterior mean + uncertainty, relative to an unobserved arm."""
    if not arms:
        return 0.
    terms = _terms(item, tokenize)
    if not terms:
        return 0.
    values = []
    for term in terms:
        positive, negative = arms.get(term, (0., 0.))
        alpha, beta = 1. + positive, 1. + negative
        total = alpha + beta
        mean = alpha / total
        deviation = math.sqrt(alpha * beta / (total * total * (total + 1.)))
        # Beta(1,1) prior: mean .5, standard deviation sqrt(1/12).
        values.append(mean + .5 * deviation - (.5 + .5 * math.sqrt(1. / 12.)))
    # Averaging prevents longer titles from gaining a larger bonus.
    return max(-MAX_BONUS, min(MAX_BONUS, 1.5 * sum(values) / len(values)))
