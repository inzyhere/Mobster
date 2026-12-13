"""Offline paired ranking evaluation; no network, telemetry or user assignment.

Use candidate pools and judgments recorded independently of the tested rankers.
Unjudged items are unknown, not negative labels. This is not a causal A/B test.
"""
import math
import statistics
import time


def _unique_ids(rows):
    return list(dict.fromkeys(str(row.get("url")) for row in rows
                              if isinstance(row, dict) and row.get("url")))


def _metrics(order, judgments, k):
    top = order[:k]
    observed = [judgments[key] for key in top if key in judgments]
    # Condensed NDCG ranks judged items only; coverage is reported separately
    # so a ranker cannot silently benefit by returning unjudged candidates.
    grades = [max(0., value) for value in observed]
    ideal = sorted((max(0., value) for value in judgments.values()), reverse=True)[:len(grades)]
    def dcg(values):
        return sum((2 ** grade - 1.) / math.log2(index + 2)
                   for index, grade in enumerate(values))
    denominator = dcg(ideal)
    return {
        "ndcg": dcg(grades) / denominator if denominator else None,
        "judgment_coverage": len(observed) / max(1, len(top)),
        "negative_rate": sum(value < 0 for value in observed) / len(observed) if observed else None,
        "fill": len(top) / k,
    }


def evaluate(cases, baseline, challenger, *, k=10):
    """Compare identical pools and point-in-time profiles on bounded replay cases.

    Each case contains candidates, profile (as of serving), surface, and
    judgments {url: grade in [-1, 3]}. No future feedback in the profile.
    Callbacks must be side-effect-free rankers; timing is diagnostic, not a SLA.
    """
    k = max(1, min(30, int(k)))
    results = []
    for case in list(cases)[:200]:
        candidates = case.get("candidates", [])[:200]
        ids = set(_unique_ids(candidates))
        profile = case.get("profile", {})
        blocked = set(profile.get("blocked_urls", []))
        eligible = ids - blocked
        judgments = {key: float(value) for key, value in case.get("judgments", {}).items()
                     if key in eligible and isinstance(value, (int, float))
                     and math.isfinite(value) and -1 <= value <= 3}
        if not judgments or not any(value > 0 for value in judgments.values()):
            continue
        result = {}
        for name, rank in (("baseline", baseline), ("challenger", challenger)):
            started = time.monotonic()
            order = _unique_ids(rank(candidates, profile, case.get("surface", "home")))
            latency = (time.monotonic() - started) * 1000
            if any(key not in eligible for key in order):
                raise ValueError("ranker returned an ineligible or unknown candidate")
            metrics = _metrics(order, judgments, k)
            metrics["latency_ms"] = latency
            result[name] = metrics
        results.append(result)
    def mean(name, metric):
        values = [row[name][metric] for row in results if row[name][metric] is not None]
        return statistics.fmean(values) if values else None
    metrics = ("ndcg", "judgment_coverage", "negative_rate", "fill", "latency_ms")
    summary = {name: {metric: mean(name, metric) for metric in metrics}
               for name in ("baseline", "challenger")}
    paired = [row["challenger"]["ndcg"] - row["baseline"]["ndcg"]
              for row in results if row["challenger"]["ndcg"] is not None
              and row["baseline"]["ndcg"] is not None]
    return {"cases": len(results), "paired_ndcg_cases": len(paired),
            "paired_ndcg_delta": statistics.fmean(paired) if paired else None,
            **summary}


def promotion_review(report):
    """Conservative offline screening; never automatically enroll live users."""
    base, candidate = report["baseline"], report["challenger"]
    if report["paired_ndcg_cases"] < 30:
        return "insufficient_evidence"
    if any(base[key] is None or candidate[key] is None
           for key in ("ndcg", "judgment_coverage", "negative_rate", "fill")):
        return "insufficient_evidence"
    if (report["paired_ndcg_delta"] >= .02
            and base["judgment_coverage"] >= .5 and candidate["judgment_coverage"] >= .5
            and candidate["judgment_coverage"] >= base["judgment_coverage"] - .01
            and candidate["negative_rate"] <= base["negative_rate"] + .01
            and candidate["fill"] >= base["fill"] - .01):
        return "eligible_for_review"
    return "retain_baseline"
