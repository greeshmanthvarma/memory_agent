"""
Reproducible Retrieval, Harness-Mode & Reflection Evaluation Runner for Coherence v2.

Runs against real PostgreSQL 16 + pgvector in an isolated ephemeral user (cleaned up on exit).

Usage:
  cd backend
  # Offline deterministic Postgres 16 + pgvector ablation benchmark (CI-safe, zero API calls):
  DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5433/coherence" \
    uv run python -m evals.runner

  # Live benchmark using real OpenAI embeddings + Jina cross-encoder + GPT-6 Luna:
  uv run python -m evals.runner --live --eval-routing --eval-reflection --compare-modes --json-out eval_results.json
"""

from __future__ import annotations

import argparse
import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import time
from typing import Any, Awaitable, Callable
import uuid

from dotenv import load_dotenv
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from app.database import normalize_async_database_url  # noqa: E402
from app.db_models import (  # noqa: E402
    ConversationModel,
    EMBEDDING_DIM,
    MemoryKind,
    MemoryModel,
    MemorySource,
    MemoryType,
    UserModel,
)
from app.harness.prompts import (  # noqa: E402
    NO_RETRY_CONTEXT,
    QUERY_ANALYSIS_SYSTEM_PROMPT,
    REFLECTION_SYSTEM_PROMPT,
    REFLECTION_USER_TEMPLATE,
    format_retrieval_results_for_prompt,
)
from app.harness.provider import close_default_provider, get_default_provider  # noqa: E402
from app.harness.runner import HarnessRunner  # noqa: E402
from app.harness.tools import translate_query_filters  # noqa: E402
from app.harness.types import (  # noqa: E402
    QueryAnalysisOutput,
    ReflectionBatchOutput,
    RunCompletedEvent,
    RunConfig,
    StructuredQueryFilters,
)
from app.services.auth_service import hash_password  # noqa: E402
from app.services.embedding_service import close_embedding_client, embed_text, embed_texts  # noqa: E402
from app.services.graph_service import (  # noqa: E402
    ExtractedEdge,
    ExtractedEntity,
    GraphExtractionOutput,
    upsert_memory_graph,
)
from app.services.memory_file_service import compile_working_memory_index  # noqa: E402
from app.services.memory_service import db_memory_to_memory, get_memory_by_query  # noqa: E402
from app.services.scoring_service import compute_composite_score  # noqa: E402
from app.services.search_service import (  # noqa: E402
    SearchFilters,
    _build_filter_clauses,
    _enable_iterative_hnsw_scan,
    _format_halfvec,
    close_search_http_client,
    detect_search_backend,
    hybrid_search_and_rerank,
    hybrid_search_candidates,
)
from app.utils.ids import uuid7  # noqa: E402
from evals.dataset import (  # noqa: E402
    BENCH_EDGES,
    BENCH_MEMORIES,
    BENCH_QUERIES,
    BENCH_REFLECTION_CASES,
    BenchEdge,
    BenchMemory,
    BenchQuery,
)
from evals.stress_dataset import get_stress_suite  # noqa: E402
from evals.metrics import (  # noqa: E402
    classification_f1,
    mrr_at_k,
    ndcg_at_k,
    percentile,
    recall_at_k,
    superseded_leak_rate,
)

# ---------------------------------------------------------------------------
# Offline deterministic semantic-projection embedder (CI-safe, zero API keys)
# ---------------------------------------------------------------------------

_CONCEPT_CLUSTERS: dict[str, tuple[str, ...]] = {
    "food_diet": ("food", "dinner", "restaurant", "diet", "dietary", "vegetarian", "tofu", "ramen", "sichuan", "spicy", "allergy", "peanut", "dishes", "eat", "tastes"),
    "reading_books": ("novel", "book", "books", "read", "reads", "reading", "fiction", "scifi", "sci", "sleep", "bed", "egan", "chiang"),
    "style_format": ("format", "answers", "terse", "concise", "bullet", "bullets", "preambles", "structured", "communication", "style"),
    "pets_dog": ("dog", "pet", "pets", "greyhound", "milo", "rescue", "home", "couch"),
    "running_race": ("race", "marathon", "half", "training", "train", "running", "run", "ran", "dipsea", "tempo", "10k", "workout", "workouts", "pull", "fitness"),
    "music_audio": ("audio", "music", "background", "playlist", "playlists", "ambient", "jazz", "electronic", "concentrate", "focus", "coding", "programming", "concert"),
    "coding_tools": ("package", "managers", "tooling", "tools", "python", "typescript", "pnpm", "uv", "pytest", "frontend"),
    "location_city": ("live", "lives", "lived", "city", "neighborhood", "mission", "district", "dolores", "francisco", "austin", "zilker", "apartment"),
    "career_work": ("work", "works", "worked", "role", "job", "engineer", "staff", "acme", "northstar", "career", "company"),
    "morning_drink": ("drink", "drinks", "morning", "matcha", "espresso", "coffee", "latte", "lattes", "uji", "standup"),
    "health_safety": ("health", "allergy", "peanut", "safety", "dental", "dentist", "cleaning", "appointment"),
}

_TOKEN_TO_CLUSTERS: dict[str, list[str]] = defaultdict(list)
for _cname, _words in _CONCEPT_CLUSTERS.items():
    for _w in _words:
        _TOKEN_TO_CLUSTERS[_w].append(_cname)


def deterministic_semantic_embed(content: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """
    Deterministic unit-normalized 1536-dim vector combining semantic concept projections
    and hashed token features so offline Postgres pgvector ablations run reproducibly.
    """
    vec = [0.0] * dim
    tokens = re.findall(r"[a-z0-9]+", content.lower())
    for tok in tokens:
        # Token hash bucket (first 1024 dims)
        h = int(hashlib.blake2b(tok.encode("utf-8"), digest_size=4).hexdigest(), 16)
        vec[h % 1024] += 1.0
        # Concept cluster bucket (dims 1024..1535) for paraphrase similarity
        for cluster in _TOKEN_TO_CLUSTERS.get(tok, ()):
            ch = int(hashlib.blake2b(f"cluster:{cluster}".encode("utf-8"), digest_size=4).hexdigest(), 16)
            vec[1024 + (ch % 512)] += 1.8

    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


# ---------------------------------------------------------------------------
# Direct single-modality Postgres SQL helpers (for pure dense/lexical ablations)
# ---------------------------------------------------------------------------


async def _dense_only_search(
    dense_vec: list[float],
    user_id: uuid.UUID,
    db: AsyncSession,
    limit: int = 10,
    filters: SearchFilters | None = None,
) -> list[str]:
    await _enable_iterative_hnsw_scan(db)
    params: dict[str, Any] = {
        "user_id": user_id,
        "qvec": _format_halfvec(dense_vec),
        "limit": limit,
    }
    where_sql = _build_filter_clauses(filters, params)
    sql = text(
        f"""
        SELECT id
        FROM memories
        WHERE {where_sql}
        ORDER BY embedding <=> CAST(:qvec AS halfvec(1536)) ASC
        LIMIT :limit
        """
    )
    rows = (await db.execute(sql, params)).scalars().all()
    return [str(r) for r in rows]


async def _lexical_only_search(
    query: str,
    user_id: uuid.UUID,
    db: AsyncSession,
    limit: int = 10,
    filters: SearchFilters | None = None,
) -> list[str]:
    use_bm25 = await detect_search_backend(db)
    params: dict[str, Any] = {"user_id": user_id, "qtext": query, "limit": limit}
    where_sql = _build_filter_clauses(filters, params)

    if use_bm25:
        sql = text(
            f"""
            SELECT id FROM (
                SELECT id,
                       content_tsv <@> to_bm25query(to_tsvector('english', :qtext), 'ix_memories_content_bm25') AS s
                FROM memories
                WHERE {where_sql}
                ORDER BY s ASC
                LIMIT :limit
            ) sub
            WHERE s < 0
            """
        )
    else:
        sql = text(
            f"""
            SELECT id
            FROM memories
            WHERE {where_sql}
              AND plainto_tsquery('english', :qtext) <> ''::tsquery
              AND content_tsv @@ plainto_tsquery('english', :qtext)
            ORDER BY ts_rank_cd(content_tsv, plainto_tsquery('english', :qtext)) DESC
            LIMIT :limit
            """
        )
    rows = (await db.execute(sql, params)).scalars().all()
    return [str(r) for r in rows]


# ---------------------------------------------------------------------------
# Ephemeral benchmark fixture seeding & teardown
# ---------------------------------------------------------------------------


async def seed_benchmark_corpus(
    db: AsyncSession,
    embed_batch_fn: Callable[[list[str]], Awaitable[list[list[float]]]],
    *,
    memories: tuple[BenchMemory, ...] = BENCH_MEMORIES,
    edges: tuple[BenchEdge, ...] = BENCH_EDGES,
) -> tuple[UserModel, dict[str, uuid.UUID]]:
    """Create an isolated ephemeral user populated with benchmark memories & graph."""
    uid = uuid7()
    suffix = uid.hex[-12:]
    user = UserModel(
        id=uid,
        email=f"eval-{suffix}@coherence.bench",
        username=f"eval_{suffix}",
        password=hash_password("benchpass123"),
    )
    db.add(user)
    await db.flush()

    now = datetime.now(timezone.utc)
    # Chunk embeddings in batches of 64 to respect API batch limits cleanly
    vectors: list[list[float]] = []
    mem_texts = [m.content for m in memories]
    for start in range(0, len(mem_texts), 64):
        vectors.extend(await embed_batch_fn(mem_texts[start : start + 64]))

    key_to_id: dict[str, uuid.UUID] = {}
    key_to_model: dict[str, MemoryModel] = {}

    for spec, vec in zip(memories, vectors):
        created = now - timedelta(days=spec.age_days)
        valid_to = (now - timedelta(days=spec.valid_to_age_days)) if spec.valid_to_age_days is not None else None
        row = MemoryModel(
            user_id=user.id,
            content=spec.content,
            embedding=vec,
            memory_type=MemoryType(spec.memory_type),
            kind=MemoryKind(spec.kind),
            memory_category=spec.memory_category,
            source=MemorySource.CHAT if spec.memory_type == "implicit" else MemorySource.MANUAL,
            tags=list(spec.tags),
            importance_score=spec.importance_score,
            access_count=spec.access_count,
            last_accessed_at=(now - timedelta(days=max(0, spec.age_days // 3))) if spec.access_count else None,
            valid_from=created,
            valid_to=valid_to,
            created_at=created,
        )
        db.add(row)
        await db.flush()
        key_to_id[spec.key] = row.id
        key_to_model[spec.key] = row

    # Link supersession chains
    for spec in memories:
        if spec.supersedes_key:
            old_row = key_to_model[spec.supersedes_key]
            new_row = key_to_model[spec.key]
            old_row.superseded_by_id = new_row.id
            old_row.superseded_at = new_row.created_at

    # Populate knowledge graph edges
    edges_by_mem: dict[str, list] = defaultdict(list)
    for edge in edges:
        edges_by_mem[edge.memory_key].append(edge)

    for mem_key, edge_specs in edges_by_mem.items():
        entities_map: dict[str, ExtractedEntity] = {}
        extracted_edges: list[ExtractedEdge] = []
        for es in edge_specs:
            entities_map.setdefault(es.subject, ExtractedEntity(canonical_name=es.subject, entity_type=es.subject_type))
            entities_map.setdefault(es.obj, ExtractedEntity(canonical_name=es.obj, entity_type=es.obj_type))
            extracted_edges.append(ExtractedEdge(subject=es.subject, predicate=es.predicate, object=es.obj))
        await upsert_memory_graph(
            memory_id=key_to_id[mem_key],
            user_id=user.id,
            extraction=GraphExtractionOutput(entities=list(entities_map.values()), edges=extracted_edges),
            db=db,
            commit=False,
        )

    await db.commit()
    return user, key_to_id


def _query_to_filters(q: BenchQuery) -> SearchFilters | None:
    if not (q.filter_category or q.filter_tags or q.filter_time_range):
        return None
    return translate_query_filters(
        StructuredQueryFilters(
            time_range=q.filter_time_range,
            memory_category=q.filter_category,
            tags=list(q.filter_tags),
        )
    )


# ---------------------------------------------------------------------------
# Retrieval ablation runner
# ---------------------------------------------------------------------------


async def run_retrieval_ablations(
    db: AsyncSession,
    *,
    live: bool = False,
    k: int = 5,
    suite: str = "v1",
    distractors: int = 300,
    use_reranker: bool = True,
) -> dict[str, Any]:
    """Run all 7 retrieval ablations against real Postgres + pgvector (v1 golden or v2 100-query stress suite)."""
    if suite == "v2":
        memories, edges, queries = get_stress_suite(distractor_count=distractors)
        bench_name = f"COHERENCE_BENCH_V2 ({len(memories)} memories, {len(queries)} queries)"
    else:
        memories, edges, queries = BENCH_MEMORIES, BENCH_EDGES, BENCH_QUERIES
        bench_name = "COHERENCE_BENCH_V1"

    if live:
        embed_batch_fn = embed_texts
        embed_one_fn = embed_text
    else:
        async def embed_batch_fn(texts: list[str]) -> list[list[float]]:
            return [deterministic_semantic_embed(t) for t in texts]

        async def embed_one_fn(text_val: str) -> list[float]:
            return deterministic_semantic_embed(text_val)

    user, key_to_id = await seed_benchmark_corpus(db, embed_batch_fn, memories=memories, edges=edges)
    uid = user.id

    retrieval_queries = [q for q in queries if q.expected_memory_keys]
    query_vectors: list[list[float]] = []
    q_texts = [q.query for q in retrieval_queries]
    for start in range(0, len(q_texts), 64):
        query_vectors.extend(await embed_batch_fn(q_texts[start : start + 64]))

    configs = [
        "markdown_working_only",
        "dense_only",
        "lexical_only",
        "hybrid_rrf",
        "hybrid_rrf_rerank",
        "hybrid_composite",
        "hybrid_graph_2hop",
    ]
    if not live or not use_reranker:
        # Avoid remote Jina API calls (offline mode or --no-rerank DB-only ablation)
        os.environ.pop("JINA_API_KEY", None)
        logging.getLogger("app.services.search_service").setLevel(logging.ERROR)

    results_by_config: dict[str, Any] = {}
    try:
        for cfg_name in configs:
            recalls, mrrs, ndcgs, leaks, latencies = [], [], [], [], []
            by_slice: dict[str, list[float]] = defaultdict(list)

            for q, qvec in zip(retrieval_queries, query_vectors):
                filters = _query_to_filters(q)
                expected_ids = [str(key_to_id[key]) for key in q.expected_memory_keys]
                superseded_ids = [str(key_to_id[key]) for key in q.superseded_keys]

                t0 = time.perf_counter()
                if cfg_name == "markdown_working_only":
                    # Tier-1 compiled MEMORY.md only (no Tier-2 vector/BM25/graph search)
                    working_md = await compile_working_memory_index(uid, db)
                    retrieved_ids = [
                        str(key_to_id[m.key])
                        for m in memories
                        if m.content in working_md
                    ]
                elif cfg_name == "dense_only":
                    retrieved_ids = await _dense_only_search(qvec, uid, db, limit=10, filters=filters)
                elif cfg_name == "lexical_only":
                    retrieved_ids = await _lexical_only_search(q.query, uid, db, limit=10, filters=filters)
                elif cfg_name == "hybrid_rrf":
                    cands = await hybrid_search_candidates(
                        q.query, qvec, uid, db, limit=15, filters=filters
                    )
                    retrieved_ids = [str(c["memory"].id) for c in cands]
                elif cfg_name == "hybrid_rrf_rerank":
                    ranked = await hybrid_search_and_rerank(
                        q.query, qvec, uid, db, limit=15, top_n=10, filters=filters
                    )
                    retrieved_ids = [str(r["memory"].id) for r in ranked]
                elif cfg_name == "hybrid_composite":
                    ranked = await hybrid_search_and_rerank(
                        q.query, qvec, uid, db, limit=15, top_n=10, filters=filters
                    )
                    rescored = sorted(
                        ranked,
                        key=lambda r: compute_composite_score(db_memory_to_memory(r["memory"]), r["similarity"]),
                        reverse=True,
                    )
                    retrieved_ids = [str(r["memory"].id) for r in rescored]
                else:  # hybrid_graph_2hop — full Coherence v2 stack
                    hits = await get_memory_by_query(
                        q.query,
                        qvec,
                        uid,
                        db,
                        limit=15,
                        top_n=10,
                        filters=filters,
                        touch_accessed=False,
                        include_graph_expansion=True,
                    )
                    retrieved_ids = [str(h["memory"].id) for h in hits]

                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                r_k = recall_at_k(retrieved_ids, expected_ids, k=k)
                recalls.append(r_k)
                mrrs.append(mrr_at_k(retrieved_ids, expected_ids, k=k))
                ndcgs.append(ndcg_at_k(retrieved_ids, expected_ids, k=k))
                leaks.append(superseded_leak_rate(retrieved_ids, superseded_ids, k=k))
                latencies.append(elapsed_ms)
                by_slice[q.slice].append(r_k)

            n = len(retrieval_queries)
            results_by_config[cfg_name] = {
                "recall_at_k": round(sum(recalls) / n, 4),
                "mrr_at_k": round(sum(mrrs) / n, 4),
                "ndcg_at_k": round(sum(ndcgs) / n, 4),
                "superseded_leak_rate": round(sum(leaks) / n, 4),
                "p50_ms": round(percentile(latencies, 50), 2),
                "p95_ms": round(percentile(latencies, 95), 2),
                "by_slice_recall": {
                    sl: round(sum(vals) / len(vals), 4) for sl, vals in sorted(by_slice.items())
                },
            }
    finally:
        await db.rollback()
        existing = await db.get(UserModel, uid)
        if existing:
            await db.delete(existing)
            await db.commit()

    return {
        "benchmark": bench_name,
        "suite": suite,
        "mode": "live" if live else "deterministic_offline",
        "k": k,
        "num_memories": len(memories),
        "num_queries": len(retrieval_queries),
        "total_queries": len(queries),
        "ablations": results_by_config,
    }


# ---------------------------------------------------------------------------
# Optional Live Routing, Reflection-F1 & Pipeline vs. Agentic Benchmarks
# ---------------------------------------------------------------------------


async def run_live_routing_eval(queries: tuple[BenchQuery, ...] = BENCH_QUERIES) -> dict[str, Any]:
    provider = get_default_provider()
    y_true, y_pred = [], []
    prompt = QUERY_ANALYSIS_SYSTEM_PROMPT.format(retry_context=NO_RETRY_CONTEXT)
    for q in queries:
        out, _ = await provider.parse_structured(
            instructions=prompt,
            user_input=q.query,
            response_model=QueryAnalysisOutput,
        )
        # Treat personal/ambiguous as retrieve vs general_knowledge as skip
        y_true.append("skip" if q.expected_intent == "general_knowledge" else "retrieve")
        y_pred.append("skip" if out.intent == "general_knowledge" else "retrieve")
    return {"num_queries": len(queries), "routing_binary": classification_f1(y_true, y_pred)}


async def run_live_reflection_eval() -> dict[str, Any]:
    provider = get_default_provider()
    y_true, y_pred = [], []
    multi_action_ok = 0
    multi_action_total = 0
    mem_by_key = {m.key: m for m in BENCH_MEMORIES}

    for case in BENCH_REFLECTION_CASES:
        existing_items = [
            {
                "memory": {
                    "id": str(uuid7()),
                    "content": mem_by_key[k].content,
                    "memory_type": mem_by_key[k].memory_type,
                    "kind": mem_by_key[k].kind,
                    "memory_category": mem_by_key[k].memory_category,
                    "tags": list(mem_by_key[k].tags),
                },
                "similarity": 0.9,
            }
            for k in case.existing_memory_keys
        ]
        user_input = REFLECTION_USER_TEMPLATE.format(
            user_message=case.user_message,
            assistant_response=case.assistant_response,
            memory_context=format_retrieval_results_for_prompt(existing_items),
        )
        batch, _ = await provider.parse_structured(
            instructions=REFLECTION_SYSTEM_PROMPT,
            user_input=user_input,
            response_model=ReflectionBatchOutput,
        )
        non_noop = [a for a in batch.actions if a.action != "none"]
        predicted = non_noop[0].action if non_noop else "none"
        y_true.append(case.expected_action)
        y_pred.append(predicted)
        if case.min_actions > 1:
            multi_action_total += 1
            if len(non_noop) >= case.min_actions:
                multi_action_ok += 1

    return {
        "num_cases": len(BENCH_REFLECTION_CASES),
        "action_metrics": classification_f1(y_true, y_pred),
        "multi_action_pass_rate": round(multi_action_ok / multi_action_total, 4) if multi_action_total else 1.0,
    }


async def run_live_mode_comparison(
    session_factory: async_sessionmaker[AsyncSession],
    sample_limit: int = 8,
) -> dict[str, Any]:
    """Compare Pipeline vs. Agentic mode head-to-head on Recall@5, latency, TTFT, tokens & cost."""
    async with session_factory() as db:
        user, key_to_id = await seed_benchmark_corpus(db, embed_texts)
        uid = user.id
        conv = ConversationModel(user_id=uid, title="Eval Mode Comparison")
        db.add(conv)
        await db.commit()
        conv_id = conv.id

    sample_queries = [q for q in BENCH_QUERIES if q.expected_memory_keys][:sample_limit]
    summary: dict[str, Any] = {}
    try:
        for mode in ("pipeline", "agentic"):
            recalls, totals, ttfts, tokens, costs = [], [], [], [], []
            runner = HarnessRunner(session_factory=session_factory, record_trace=False)
            for q in sample_queries:
                cfg = RunConfig(user_id=uid, conversation_id=conv_id, user_message=q.query, mode=mode)
                completed: RunCompletedEvent | None = None
                async for ev in runner.run(cfg):
                    if isinstance(ev, RunCompletedEvent):
                        completed = ev
                if completed is None:
                    continue
                expected_ids = [str(key_to_id[k]) for k in q.expected_memory_keys]
                got_ids = [m.id for m in completed.retrieved_memories]
                recalls.append(recall_at_k(got_ids, expected_ids, k=5))
                totals.append(completed.total_ms)
                if completed.ttft_ms is not None:
                    ttfts.append(completed.ttft_ms)
                tokens.append(completed.input_tokens + completed.output_tokens)
                costs.append(completed.cost_usd)

            n = max(1, len(recalls))
            summary[mode] = {
                "queries": len(recalls),
                "recall_at_5": round(sum(recalls) / n, 4),
                "p50_total_ms": round(percentile(totals, 50), 1),
                "p95_total_ms": round(percentile(totals, 95), 1),
                "p50_ttft_ms": round(percentile(ttfts, 50), 1),
                "avg_tokens": round(sum(tokens) / n, 1),
                "total_cost_usd": round(sum(costs), 5),
            }
    finally:
        async with session_factory() as db:
            existing = await db.get(UserModel, uid)
            if existing:
                await db.delete(existing)
                await db.commit()

    return summary


# ---------------------------------------------------------------------------
# Markdown formatting & CLI entry point
# ---------------------------------------------------------------------------


def format_markdown_report(report: dict[str, Any]) -> str:
    k = report["k"]
    lines = [
        f"## {report['benchmark']} ({report['mode']} · {report['num_memories']} memories · {report['num_queries']} retrieval queries)",
        "",
        f"| Configuration | Recall@{k} | MRR@{k} | NDCG@{k} | Stale Leak | P50 (ms) | P95 (ms) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for cfg, m in report["ablations"].items():
        lines.append(
            f"| `{cfg}` | {m['recall_at_k']:.3f} | {m['mrr_at_k']:.3f} | {m['ndcg_at_k']:.3f} "
            f"| {m['superseded_leak_rate']:.3f} | {m['p50_ms']:.1f} | {m['p95_ms']:.1f} |"
        )

    # Per-slice Recall@K breakdown
    slices = sorted({sl for m in report["ablations"].values() for sl in m["by_slice_recall"]})
    lines.extend(
        [
            "",
            f"### Recall@{k} by Query Slice",
            "",
            "| Configuration | " + " | ".join(f"`{s}`" for s in slices) + " |",
            "|---|" + "|".join("---:" for _ in slices) + "|",
        ]
    )
    for cfg, m in report["ablations"].items():
        vals = " | ".join(f"{m['by_slice_recall'].get(s, 0.0):.3f}" for s in slices)
        lines.append(f"| `{cfg}` | {vals} |")

    if "routing" in report:
        rm = report["routing"]["routing_binary"]
        lines.extend(
            [
                "",
                "### Intent Routing (Retrieve vs. Skip General Knowledge)",
                f"- Accuracy: **{rm['accuracy']:.3f}** · Macro-F1: **{rm['macro_f1']:.3f}** ({report['routing']['num_queries']} queries)",
            ]
        )

    if "reflection" in report:
        rf = report["reflection"]["action_metrics"]
        lines.extend(
            [
                "",
                "### Reflection Action Quality (`none | create | update | merge`)",
                f"- Accuracy: **{rf['accuracy']:.3f}** · Macro-F1: **{rf['macro_f1']:.3f}** · Multi-action pass: **{report['reflection']['multi_action_pass_rate']:.3f}**",
            ]
        )

    if "mode_comparison" in report:
        lines.extend(
            [
                "",
                "### Pipeline vs. Agentic Mode",
                "",
                "| Mode | Recall@5 | P50 Total (ms) | P95 Total (ms) | P50 TTFT (ms) | Avg Tokens | Total Cost |",
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for mode, mm in report["mode_comparison"].items():
            lines.append(
                f"| `{mode}` | {mm['recall_at_5']:.3f} | {mm['p50_total_ms']:.1f} | {mm['p95_total_ms']:.1f} "
                f"| {mm['p50_ttft_ms']:.1f} | {mm['avg_tokens']:.0f} | ${mm['total_cost_usd']:.5f} |"
            )

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Coherence v2 evaluation & ablation suite")
    parser.add_argument("--live", action="store_true", help="Use live OpenAI + Jina APIs instead of deterministic offline vectors")
    parser.add_argument("--no-rerank", action="store_true", help="Disable remote Jina reranker to measure pure Postgres pgvector + BM25 + graph")
    parser.add_argument(
        "--suite", choices=("golden", "stress", "v1", "v2"), default="golden",
        help="Choose the golden suite (27 memories, 25 queries) or the stress suite (410 memories, 100 queries).",
    )
    parser.add_argument("--distractors", type=int, default=300, help="Number of hard distractor memories for the stress suite (default: 300)")
    parser.add_argument("--k", type=int, default=5, help="Cutoff K for Recall@K, MRR@K, NDCG@K (default: 5)")
    parser.add_argument("--eval-routing", action="store_true", help="Run live intent-routing evaluation (requires --live)")
    parser.add_argument("--eval-reflection", action="store_true", help="Run live reflection action F1 evaluation (requires --live)")
    parser.add_argument("--compare-modes", action="store_true", help="Run live Pipeline vs. Agentic comparison (requires --live)")
    parser.add_argument("--json-out", type=str, default=None, help="Optional file path to write JSON report")
    args = parser.parse_args()
    args.suite = {"golden": "v1", "stress": "v2"}.get(args.suite, args.suite)

    raw_url = os.getenv("TEST_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not raw_url:
        raise SystemExit("DATABASE_URL or TEST_DATABASE_URL must be set")
    url, connect_args = normalize_async_database_url(raw_url)

    async def _run() -> None:
        eng = create_async_engine(url, connect_args=connect_args, future=True)
        factory = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
        try:
            async with factory() as db:
                report = await run_retrieval_ablations(
                    db,
                    live=args.live,
                    k=args.k,
                    suite=args.suite,
                    distractors=args.distractors,
                    use_reranker=not args.no_rerank,
                )

            if args.live and args.eval_routing:
                _, _, routing_queries = get_stress_suite(args.distractors) if args.suite == "v2" else (None, None, BENCH_QUERIES)
                report["routing"] = await run_live_routing_eval(routing_queries)
            if args.live and args.eval_reflection:
                report["reflection"] = await run_live_reflection_eval()
            if args.live and args.compare_modes:
                report["mode_comparison"] = await run_live_mode_comparison(factory)

            print(format_markdown_report(report))
            if args.json_out:
                Path(args.json_out).write_text(json.dumps(report, indent=2), encoding="utf-8")
                print(f"\nWrote JSON report to {args.json_out}")
        finally:
            await close_search_http_client()
            await close_embedding_client()
            await close_default_provider()
            await eng.dispose()

    asyncio.run(_run())


if __name__ == "__main__":
    main()
