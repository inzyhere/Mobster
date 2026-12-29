"""Operator-run evaluation of actual first-party video index results.

No provider calls, production writes, automatic deployment or user telemetry.
Judgments are independently reviewed URL grades (0 irrelevant, 1 related,
2 relevant, 3 exact). Unknown results remain unjudged.
"""
import argparse
import json
import math
import os
from pathlib import Path
import statistics
import time
from urllib.parse import urlsplit

from .video_search import document_page, episode, identity, public_url, rank

MAX_CASES = 200
MAX_BYTES = 2 * 1024 * 1024


def load_cases(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("evaluation input too large")
    cases = json.loads(raw)
    if not isinstance(cases, list) or not 1 <= len(cases) <= MAX_CASES:
        raise ValueError("invalid case count")
    output = []
    seen = set()
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError("invalid evaluation case")
        query = case.get("query")
        category = case.get("category")
        if (not isinstance(query, str) or not 1 <= len(query.strip()) <= 512
                or any(ord(c) < 32 for c in query)
                or not isinstance(category, str) or not 1 <= len(category) <= 80
                or query.strip().casefold() in seen):
            raise ValueError("invalid or duplicate query")
        seen.add(query.strip().casefold())
        raw_grades = case.get("judgments", {})
        if not isinstance(raw_grades, dict) or len(raw_grades) > 200:
            raise ValueError("invalid judgments")
        grades = {}
        for url, grade in raw_grades.items():
            safe = public_url(url)
            if not safe or type(grade) is not int or not 0 <= grade <= 3:
                raise ValueError("invalid judgment")
            key = identity(safe)
            if key in grades and grades[key] != grade:
                raise ValueError("conflicting canonical judgments")
            grades[key] = grade
        output.append((query.strip(), category, grades))
    return output


def dcg(grades):
    return sum((2 ** grade - 1) / math.log2(i + 2)
               for i, grade in enumerate(grades))


def score(query, results, judgments, k=10):
    if not 1 <= k <= 20 or len(results) > 20:
        raise ValueError("invalid evaluation bounds")
    top = results[:k]
    seen = set()
    domains = set()
    top5_domains = set()
    grades = []
    duplicate = document = invalid = wrong_episode = 0
    first_relevant = None
    requested = episode(query)
    for position, item in enumerate(top, 1):
        url = public_url(item.get("url")) if isinstance(item, dict) else None
        if not url:
            invalid += 1
            continue
        key = identity(url)
        if key in seen:
            duplicate += 1
            continue
        seen.add(key)
        host = urlsplit(url).hostname.removeprefix("www.")
        domains.add(host)
        if position <= 5:
            top5_domains.add(host)
        if document_page(url) or item.get("content_type") != "video":
            document += 1
        title = item.get("title")
        observed = episode(title) if isinstance(title, str) else None
        if requested and observed and requested != observed:
            wrong_episode += 1
        if key in judgments:
            grade = judgments[key]
            grades.append(grade)
            if grade >= 2 and first_relevant is None:
                first_relevant = position
    ideal = dcg(sorted(judgments.values(), reverse=True)[:len(grades)])
    # Condensed nDCG excludes unknown labels; coverage is always reported.
    # MRR is withheld if any preceding result is unknown or invalid.
    fully_judged = len(grades) == len(top)
    positive_pool = any(g >= 2 for g in judgments.values())
    mrr = (1 / first_relevant if first_relevant else 0.0) if fully_judged and positive_pool else None
    return {
        "returned": len(top), "zero_result": not top,
        "duplicate_count": duplicate, "document_count": document,
        "invalid_count": invalid, "wrong_episode_count": wrong_episode,
        "distinct_domains": len(domains),
        "distinct_domains_at_5": len(top5_domains),
        "judgment_coverage": len(grades) / len(top) if top else None,
        "condensed_ndcg": dcg(grades) / ideal if ideal else None,
        "mrr": mrr,
        "known_relevant_recall": (sum(g >= 2 for g in grades) /
                                  sum(g >= 2 for g in judgments.values())) if positive_pool else None,
    }


def evaluate(cases, fetch, k=10):
    if not 1 <= k <= 20:
        raise ValueError("invalid top-k")
    records = []
    for query, category, grades in cases:
        started = time.monotonic()
        try:
            results = fetch(query, k)
            metrics = score(query, results, grades, k)
        except Exception:
            # No raw exception: database errors can contain credentials or URLs.
            records.append({"query": query, "category": category, "status": "error"})
            continue
        records.append({"query": query, "category": category, "status": "ok",
                        "latency_ms": (time.monotonic() - started) * 1000, **metrics})
    ok = [r for r in records if r["status"] == "ok"]
    def mean(key):
        values = [r[key] for r in ok if r[key] is not None]
        return statistics.fmean(values) if values else None
    latencies = sorted(r["latency_ms"] for r in ok)
    return {
        "k": k, "queries": len(records), "successful": len(ok),
        "errors": len(records) - len(ok),
        "zero_result_rate": mean("zero_result"),
        "mean_distinct_domains": mean("distinct_domains"),
        "mean_distinct_domains_at_5": mean("distinct_domains_at_5"),
        "median_ms": statistics.median(latencies) if latencies else None,
        "judgment_coverage": mean("judgment_coverage"),
        "condensed_ndcg": mean("condensed_ndcg"),
        "ndcg_queries": sum(r["condensed_ndcg"] is not None for r in ok),
        "mrr": mean("mrr"),
        "mrr_queries": sum(r["mrr"] is not None for r in ok),
        "known_relevant_recall": mean("known_relevant_recall"),
        "p95_ms": latencies[math.ceil(.95 * len(latencies)) - 1] if latencies else None,
        **{key: sum(r[key] for r in ok) for key in
           ("duplicate_count", "document_count", "invalid_count", "wrong_episode_count")},
        "results": records,
    }


def main():
    parser = argparse.ArgumentParser(description="Evaluate the actual Neon video index (read-only)")
    parser.add_argument("cases", type=Path)
    parser.add_argument("--k", type=int, default=10, choices=range(1, 21))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cases = load_cases(args.cases)
    # Explicitly selected rehearsal database only; no migration or import.
    import psycopg
    from .video_index import search_index
    def fetch(query, k):
        with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as db:
            with db.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SET LOCAL statement_timeout='3000ms'")
            rows, _ = search_index(db, query, 0, k)
        return rank(query, rows)
    report = evaluate(cases, fetch, args.k)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in report.items() if k != "results"}))


if __name__ == "__main__":
    main()
