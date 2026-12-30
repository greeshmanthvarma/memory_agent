from __future__ import annotations

from collections import Counter

import pytest
from sqlalchemy import func, select

from app.db_models import UserModel
from evals.dataset import BENCH_EDGES, BENCH_MEMORIES, BENCH_QUERIES, BENCH_REFLECTION_CASES
from evals.stress_dataset import get_stress_suite
from evals.metrics import (
    classification_f1,
    mrr_at_k,
    ndcg_at_k,
    percentile,
    recall_at_k,
    superseded_leak_rate,
)
from evals.runner import format_markdown_report, run_retrieval_ablations
from evals.longmemeval_runner import QUESTION_TYPES, fuse_session_ranks, stratified_sample


def test_longmemeval_sample_is_balanced_and_reproducible():
    rows = [
        {"question_type": category, "question_id": f"{category}-{index}"}
        for category in QUESTION_TYPES
        for index in range(12)
    ]
    sample = stratified_sample(rows, limit=60, seed=42)
    assert Counter(row["question_type"] for row in sample) == dict.fromkeys(QUESTION_TYPES, 10)
    assert len({row["question_id"] for row in sample}) == 60
    assert sample == stratified_sample(list(reversed(rows)), limit=60, seed=42)
    assert sample != stratified_sample(rows, limit=60, seed=43)

    uneven = [row for row in rows if row["question_type"] != QUESTION_TYPES[0] or row["question_id"].endswith("-0")]
    remainder = stratified_sample(uneven, limit=13, seed=42)
    counts = Counter(row["question_type"] for row in remainder)
    assert counts[QUESTION_TYPES[0]] == 1
    assert sorted(counts.values()) == [1, 2, 2, 2, 3, 3]


def test_longmemeval_rrf_fuses_session_ranks_without_double_counting():
    assert fuse_session_ranks(["raw", "both", "both"], ["derived", "both", "tail"]) == [
        "both", "derived", "raw", "tail",
    ]
    assert fuse_session_ranks(["a", "a", "b", "b", "c"]) == ["a", "b", "c"]
    assert fuse_session_ranks([], ["only"]) == ["only"]
    assert fuse_session_ranks([], []) == []


def test_ir_metrics_math():
    assert recall_at_k(["a", "b", "c"], ["a", "c"], k=2) == pytest.approx(0.5)
    assert recall_at_k(["a", "b", "c"], ["a", "c"], k=3) == pytest.approx(1.0)
    assert mrr_at_k(["x", "a", "b"], ["a", "b"], k=5) == pytest.approx(0.5)
    assert mrr_at_k(["x", "y"], ["a"], k=5) == 0.0
    assert ndcg_at_k(["a", "b"], ["a", "b"], k=5) == pytest.approx(1.0)
    assert ndcg_at_k(["x", "a"], ["a"], k=5) < 1.0
    assert superseded_leak_rate(["old", "new"], ["old"], k=5) == 1.0
    assert superseded_leak_rate(["new", "other"], ["old"], k=5) == 0.0
    assert percentile([10, 20, 30, 40, 50], 50) == pytest.approx(30.0)
    assert percentile([10, 20, 30, 40, 50], 95) == pytest.approx(48.0)


def test_classification_f1_perfect_and_imperfect():
    perfect = classification_f1(["create", "none", "update"], ["create", "none", "update"])
    assert perfect["accuracy"] == 1.0
    assert perfect["macro_f1"] == 1.0

    mixed = classification_f1(["create", "create", "none", "none"], ["create", "none", "none", "none"])
    assert mixed["accuracy"] == pytest.approx(0.75)
    assert 0.0 < mixed["macro_f1"] < 1.0


def test_benchmark_dataset_referential_integrity_and_slice_coverage():
    keys = {m.key for m in BENCH_MEMORIES}
    assert len(keys) == len(BENCH_MEMORIES)
    for m in BENCH_MEMORIES:
        if m.supersedes_key:
            assert m.supersedes_key in keys
    for edge in BENCH_EDGES:
        assert edge.memory_key in keys
    slices = set()
    for q in BENCH_QUERIES:
        slices.add(q.slice)
        for k in q.expected_memory_keys + q.superseded_keys:
            assert k in keys
    assert slices == {
        "single_hop_semantic",
        "exact_lexical",
        "bi_temporal_supersession",
        "multi_hop_graph",
        "filtered_temporal",
        "negative_general",
    }
    for case in BENCH_REFLECTION_CASES:
        for k in case.existing_memory_keys:
            assert k in keys


def test_stress_suite_v2_integrity_and_scale():
    memories, edges, queries = get_stress_suite(distractor_count=300, superseded_distractors=30)
    assert len(memories) >= 400
    assert len(queries) == 100
    keys = {m.key for m in memories}
    assert len(keys) == len(memories)
    for m in memories:
        if m.supersedes_key:
            assert m.supersedes_key in keys
    for edge in edges:
        assert edge.memory_key in keys
    for q in queries:
        for k in q.expected_memory_keys + q.superseded_keys:
            assert k in keys


async def test_retrieval_ablations_on_real_pgvector_and_cleanup(db_session):
    users_before = (await db_session.execute(select(func.count(UserModel.id)))).scalar_one()

    report = await run_retrieval_ablations(db_session, live=False, k=5)
    ablations = report["ablations"]

    # Zero stale/superseded memory leaks across every configuration
    for cfg_name, metrics in ablations.items():
        assert metrics["superseded_leak_rate"] == 0.0, f"{cfg_name} leaked superseded memory"

    # Hybrid RRF matches or beats both single-modality baselines
    assert ablations["hybrid_rrf"]["recall_at_k"] >= ablations["lexical_only"]["recall_at_k"]
    assert ablations["hybrid_rrf"]["recall_at_k"] >= ablations["dense_only"]["recall_at_k"]

    # 2-hop recursive-CTE graph expansion strictly boosts multi_hop_graph Recall@5
    assert (
        ablations["hybrid_graph_2hop"]["by_slice_recall"]["multi_hop_graph"]
        > ablations["hybrid_composite"]["by_slice_recall"]["multi_hop_graph"]
    )
    assert ablations["hybrid_graph_2hop"]["recall_at_k"] >= ablations["hybrid_rrf"]["recall_at_k"]

    md = format_markdown_report(report)
    assert "COHERENCE_BENCH_V1" in md
    assert "`hybrid_graph_2hop`" in md

    # Ephemeral benchmark user cleaned up completely
    users_after = (await db_session.execute(select(func.count(UserModel.id)))).scalar_one()
    assert users_after == users_before
