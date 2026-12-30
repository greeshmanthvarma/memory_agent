"""
Single-store Postgres hybrid retrieval service:
- Dense semantic search via pgvector HALFVEC(1536) HNSW + iterative index scans
- Lexical BM25 via Neon Lakebase Search (lakebase_text) when available,
  falling back automatically to native Postgres tsvector GIN + ts_rank_cd
- Server-side SQL Reciprocal Rank Fusion (RRF) returning full MemoryModel rows in 1 round trip
- Async Jina cross-encoder reranking via shared httpx.AsyncClient
- Exact dense cosine similarity deduplication (> 0.90)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import logging
import os
from typing import Any
import uuid

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db_models import MemoryModel

logger = logging.getLogger(__name__)

JINA_RERANK_URL = "https://api.jina.ai/v1/rerank"
JINA_RERANK_MODEL = "jina-reranker-v1-base-en"
DEFAULT_RRF_K = 60

_http_client: httpx.AsyncClient | None = None
_use_lakebase_bm25: bool | None = None


@dataclass
class SearchFilters:
    memory_category: str | None = None
    memory_type: str | None = None
    kind: str | None = None
    tags: list[str] | None = None
    valid_after: datetime | None = None
    valid_before: datetime | None = None


def _get_http_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
    return _http_client


async def close_search_http_client() -> None:
    global _http_client
    if _http_client is not None and not _http_client.is_closed:
        await _http_client.aclose()
    _http_client = None


def _format_halfvec(vector: list[float]) -> str:
    """Format a Python float list as a pgvector literal string '[0.1,0.2,...]'."""
    return "[" + ",".join(f"{v:.8g}" for v in vector) + "]"


async def detect_search_backend(db: AsyncSession, force_refresh: bool = False) -> bool:
    """Return True if Neon's lakebase_bm25 index is installed on memories.content_tsv."""
    global _use_lakebase_bm25
    if _use_lakebase_bm25 is not None and not force_refresh:
        return _use_lakebase_bm25
    try:
        res = await db.execute(
            text(
                """
                SELECT 1
                FROM pg_indexes
                WHERE schemaname = 'public'
                  AND tablename = 'memories'
                  AND indexname = 'ix_memories_content_bm25'
                LIMIT 1
                """
            )
        )
        _use_lakebase_bm25 = bool(res.scalar())
        logger.info("Lexical search backend: %s", "lakebase_bm25" if _use_lakebase_bm25 else "tsvector_gin")
    except Exception as exc:
        logger.warning("Failed to detect lakebase_bm25 index, defaulting to tsvector_gin: %s", exc)
        _use_lakebase_bm25 = False
    return _use_lakebase_bm25


async def _enable_iterative_hnsw_scan(db: AsyncSession) -> None:
    """Enable pgvector 0.8+ iterative HNSW scan inside a savepoint so older versions degrade safely."""
    try:
        async with db.begin_nested():
            await db.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    except Exception:
        # pgvector < 0.8 does not define hnsw.iterative_scan; safe to continue without it
        pass


def _build_filter_clauses(filters: SearchFilters | None, params: dict[str, Any]) -> str:
    """Build parameterized SQL WHERE predicates for optional retrieval filters."""
    clauses = [
        "user_id = :user_id",
        "superseded_by_id IS NULL",
        "archived_at IS NULL",
        "(kind = 'episodic'::memory_kind OR valid_to IS NULL OR valid_to > NOW())",
    ]
    if filters is None:
        return " AND ".join(clauses)

    if filters.memory_category:
        clauses.append("memory_category = :filter_category")
        params["filter_category"] = filters.memory_category
    if filters.memory_type:
        clauses.append("memory_type = CAST(:filter_memory_type AS memory_type)")
        params["filter_memory_type"] = filters.memory_type
    if filters.kind:
        clauses.append("kind = CAST(:filter_kind AS memory_kind)")
        params["filter_kind"] = filters.kind
    if filters.tags:
        clauses.append("tags && CAST(:filter_tags AS varchar[])")
        params["filter_tags"] = filters.tags
    if filters.valid_after:
        clauses.append("(valid_to IS NULL OR valid_to >= :filter_valid_after)")
        params["filter_valid_after"] = filters.valid_after
    if filters.valid_before:
        clauses.append("valid_from <= :filter_valid_before")
        params["filter_valid_before"] = filters.valid_before

    return " AND ".join(clauses)


async def find_similar_memories_cosine(
    content: str,
    dense_embedding: list[float],
    user_id: uuid.UUID,
    db: AsyncSession,
    threshold: float = 0.90,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """
    Exact dense cosine similarity check for semantic deduplication.
    Returns active memories strictly above `threshold` (cosine similarity in [0, 1])
    whose content differs from `content` (exact matches are handled separately).
    """
    await _enable_iterative_hnsw_scan(db)
    sql = text(
        """
        SELECT
            id,
            content,
            1.0 - (embedding <=> CAST(:qvec AS halfvec(1536))) AS similarity
        FROM memories
        WHERE user_id = :user_id
          AND superseded_by_id IS NULL
          AND archived_at IS NULL
          AND (kind = 'episodic'::memory_kind OR valid_to IS NULL OR valid_to > NOW())
          AND content <> :content
        ORDER BY embedding <=> CAST(:qvec AS halfvec(1536)) ASC
        LIMIT :limit
        """
    )
    result = await db.execute(
        sql,
        {
            "user_id": user_id,
            "content": content,
            "qvec": _format_halfvec(dense_embedding),
            "limit": limit,
        },
    )
    matches = []
    for row in result.mappings():
        sim = float(row["similarity"])
        if sim > threshold:
            matches.append({"id": row["id"], "content": row["content"], "similarity": sim})
    return matches


async def hybrid_search_candidates(
    query: str,
    dense_query_vector: list[float],
    user_id: uuid.UUID,
    db: AsyncSession,
    limit: int = 15,
    prefetch_limit: int = 40,
    rrf_k: int = DEFAULT_RRF_K,
    filters: SearchFilters | None = None,
) -> list[dict[str, Any]]:
    """
    Single-query Postgres hybrid search:
    - Dense CTE: pgvector HALFVEC(1536) HNSW cosine distance
    - Lexical CTE: Neon lakebase_bm25 (or native tsvector GIN + ts_rank_cd)
    - Fused with Reciprocal Rank Fusion (RRF) and hydrated into MemoryModel instances.
    """
    use_bm25 = await detect_search_backend(db)
    await _enable_iterative_hnsw_scan(db)

    params: dict[str, Any] = {
        "user_id": user_id,
        "qvec": _format_halfvec(dense_query_vector),
        "qtext": query,
        "prefetch_limit": prefetch_limit,
        "rrf_k": rrf_k,
        "limit": limit,
    }
    where_sql = _build_filter_clauses(filters, params)

    if use_bm25:
        lexical_cte = f"""
        lexical AS (
            SELECT
                id,
                ROW_NUMBER() OVER (ORDER BY bm25_score ASC) AS rk
            FROM (
                SELECT
                    id,
                    content_tsv <@> to_bm25query(to_tsvector('english', :qtext), 'ix_memories_content_bm25') AS bm25_score
                FROM memories
                WHERE {where_sql}
                ORDER BY bm25_score ASC
                LIMIT :prefetch_limit
            ) scored
            WHERE bm25_score < 0
        )
        """
    else:
        lexical_cte = f"""
        lexical AS (
            SELECT
                id,
                ROW_NUMBER() OVER (
                    ORDER BY ts_rank_cd(content_tsv, plainto_tsquery('english', :qtext)) DESC
                ) AS rk
            FROM memories
            WHERE {where_sql}
              AND plainto_tsquery('english', :qtext) <> ''::tsquery
              AND content_tsv @@ plainto_tsquery('english', :qtext)
            ORDER BY ts_rank_cd(content_tsv, plainto_tsquery('english', :qtext)) DESC
            LIMIT :prefetch_limit
        )
        """

    sql = text(
        f"""
        WITH dense AS (
            SELECT
                id,
                1.0 - (embedding <=> CAST(:qvec AS halfvec(1536))) AS dense_sim,
                ROW_NUMBER() OVER (ORDER BY embedding <=> CAST(:qvec AS halfvec(1536)) ASC) AS rk
            FROM memories
            WHERE {where_sql}
            ORDER BY embedding <=> CAST(:qvec AS halfvec(1536)) ASC
            LIMIT :prefetch_limit
        ),
        {lexical_cte},
        fused AS (
            SELECT
                COALESCE(d.id, l.id) AS id,
                COALESCE(d.dense_sim, 0.0) AS dense_sim,
                (
                    COALESCE(1.0 / (:rrf_k + d.rk), 0.0) +
                    COALESCE(1.0 / (:rrf_k + l.rk), 0.0)
                ) AS rrf_score
            FROM dense d
            FULL OUTER JOIN lexical l ON d.id = l.id
        )
        SELECT id, dense_sim, rrf_score
        FROM fused
        ORDER BY rrf_score DESC, dense_sim DESC
        LIMIT :limit
        """
    )

    rows = (await db.execute(sql, params)).mappings().all()
    if not rows:
        return []

    ordered_ids = [row["id"] for row in rows]
    scores_by_id = {
        row["id"]: {
            "rrf_score": float(row["rrf_score"]),
            "dense_similarity": float(row["dense_sim"]),
        }
        for row in rows
    }

    # Single batched IN query to hydrate full ORM objects (no N+1)
    orm_rows = (
        await db.execute(select(MemoryModel).where(MemoryModel.id.in_(ordered_ids)))
    ).scalars().all()
    by_id = {m.id: m for m in orm_rows}

    candidates = []
    for mid in ordered_ids:
        mem = by_id.get(mid)
        if mem is None:
            continue
        meta = scores_by_id[mid]
        candidates.append(
            {
                "memory": mem,
                "rrf_score": meta["rrf_score"],
                "dense_similarity": meta["dense_similarity"],
            }
        )
    return candidates


async def rerank_candidates(
    query: str,
    candidates: list[dict[str, Any]],
    top_n: int = 10,
) -> list[dict[str, Any]]:
    """
    Rerank hybrid search candidates with Jina cross-encoder asynchronously.
    Falls back cleanly to RRF ordering if JINA_API_KEY is unset or Jina fails.
    """
    if not candidates:
        return []

    jina_api_key = (os.getenv("JINA_API_KEY") or "").strip()
    if not jina_api_key:
        logger.warning("JINA_API_KEY not set; falling back to RRF ranking")
        return [
            {
                "memory": c["memory"],
                "similarity": c["dense_similarity"] or c["rrf_score"],
                "rrf_score": c["rrf_score"],
            }
            for c in candidates[:top_n]
        ]

    documents = [c["memory"].content for c in candidates]
    payload = {
        "model": JINA_RERANK_MODEL,
        "query": query,
        "top_n": min(top_n, len(documents)),
        "documents": documents,
        "return_documents": False,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {jina_api_key}",
    }

    try:
        client = _get_http_client()
        response = await client.post(JINA_RERANK_URL, headers=headers, json=payload)
        response.raise_for_status()
        body = response.json()
        results = body.get("results", [])
        reranked = []
        for item in results:
            idx = item["index"]
            cand = candidates[idx]
            reranked.append(
                {
                    "memory": cand["memory"],
                    "similarity": float(item["relevance_score"]),
                    "rrf_score": cand["rrf_score"],
                }
            )
        return reranked
    except Exception as exc:
        logger.warning("Jina rerank failed (%s); falling back to RRF ranking", exc)
        return [
            {
                "memory": c["memory"],
                "similarity": c["dense_similarity"] or c["rrf_score"],
                "rrf_score": c["rrf_score"],
            }
            for c in candidates[:top_n]
        ]


async def hybrid_search_and_rerank(
    query: str,
    dense_query_vector: list[float],
    user_id: uuid.UUID,
    db: AsyncSession,
    limit: int = 15,
    top_n: int = 10,
    filters: SearchFilters | None = None,
) -> list[dict[str, Any]]:
    """Run Postgres hybrid search (pgvector + BM25/FTS RRF) followed by async Jina reranking."""
    candidates = await hybrid_search_candidates(
        query=query,
        dense_query_vector=dense_query_vector,
        user_id=user_id,
        db=db,
        limit=limit,
        filters=filters,
    )
    if not candidates:
        return []
    return await rerank_candidates(query=query, candidates=candidates, top_n=top_n)
