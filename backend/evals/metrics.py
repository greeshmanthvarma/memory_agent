"""Information retrieval, latency percentile, and classification metrics for Coherence evals."""

from __future__ import annotations

from collections import Counter
import math
from typing import Iterable, Sequence


def recall_at_k(retrieved_ids: Sequence[str], relevant_ids: Iterable[str], k: int = 5) -> float:
    """Fraction of expected relevant memories present in the top-k retrieved IDs."""
    rel = set(relevant_ids)
    if not rel:
        return 1.0
    top_k = set(retrieved_ids[:k])
    return len(top_k & rel) / len(rel)


def mrr_at_k(retrieved_ids: Sequence[str], relevant_ids: Iterable[str], k: int = 5) -> float:
    """Reciprocal rank of the first relevant memory within top-k (0.0 if none)."""
    rel = set(relevant_ids)
    if not rel:
        return 1.0
    for rank, item_id in enumerate(retrieved_ids[:k], start=1):
        if item_id in rel:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(retrieved_ids: Sequence[str], relevant_ids: Iterable[str], k: int = 5) -> float:
    """Binary Normalized Discounted Cumulative Gain at k."""
    rel = set(relevant_ids)
    if not rel:
        return 1.0
    dcg = 0.0
    for rank, item_id in enumerate(retrieved_ids[:k], start=1):
        if item_id in rel:
            dcg += 1.0 / math.log2(rank + 1)
    ideal_hits = min(len(rel), k)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    return (dcg / idcg) if idcg > 0 else 0.0


def superseded_leak_rate(retrieved_ids: Sequence[str], superseded_ids: Iterable[str], k: int = 5) -> float:
    """1.0 if any superseded/stale memory leaked into top-k, else 0.0."""
    stale = set(superseded_ids)
    if not stale:
        return 0.0
    return 1.0 if any(item_id in stale for item_id in retrieved_ids[:k]) else 0.0


def percentile(values: Sequence[float], pct: float) -> float:
    """Linear-interpolated percentile (pct in [0, 100]). Returns 0.0 for empty input."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    pos = (pct / 100.0) * (len(ordered) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(ordered[lo])
    frac = pos - lo
    return float(ordered[lo] * (1.0 - frac) + ordered[hi] * frac)


def classification_f1(y_true: Sequence[str], y_pred: Sequence[str]) -> dict[str, float]:
    """Compute accuracy, macro precision, macro recall, and macro F1 across observed labels."""
    if len(y_true) != len(y_pred):
        raise ValueError("y_true and y_pred must have identical length")
    if not y_true:
        return {"accuracy": 0.0, "macro_precision": 0.0, "macro_recall": 0.0, "macro_f1": 0.0}

    labels = sorted(set(y_true) | set(y_pred))
    correct = sum(1 for t, p in zip(y_true, y_pred) if t == p)
    tp: Counter[str] = Counter()
    fp: Counter[str] = Counter()
    fn: Counter[str] = Counter()
    for t, p in zip(y_true, y_pred):
        if t == p:
            tp[t] += 1
        else:
            fp[p] += 1
            fn[t] += 1

    precisions, recalls, f1s = [], [], []
    for lbl in labels:
        p = tp[lbl] / (tp[lbl] + fp[lbl]) if (tp[lbl] + fp[lbl]) > 0 else 0.0
        r = tp[lbl] / (tp[lbl] + fn[lbl]) if (tp[lbl] + fn[lbl]) > 0 else 0.0
        f1 = (2 * p * r / (p + r)) if (p + r) > 0 else 0.0
        precisions.append(p)
        recalls.append(r)
        f1s.append(f1)

    n = len(labels)
    return {
        "accuracy": round(correct / len(y_true), 4),
        "macro_precision": round(sum(precisions) / n, 4),
        "macro_recall": round(sum(recalls) / n, 4),
        "macro_f1": round(sum(f1s) / n, 4),
    }
