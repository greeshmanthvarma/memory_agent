from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db_models import (
    MemoryKind,
    MemoryModel,
    MemoryMutationQueueModel,
    MemorySource,
    MemoryType,
)
from app.models import Memory, MemoryCreate, MemoryUpdate
from app.services.db_service import (
    db_create_memory,
    db_delete_memory,
    db_get_memory_by_content,
    db_get_memory_by_id,
    db_mark_mutation_discarded,
    db_touch_memories_accessed,
    db_update_memory,
)
from app.services.graph_service import expand_memories_via_graph
from app.services.scoring_service import compute_composite_score
from app.services.search_service import (
    SearchFilters,
    find_similar_memories_cosine,
    hybrid_search_and_rerank,
)

DEDUP_COSINE_THRESHOLD = 0.90


async def check_similar_memories(
    content: str,
    dense_embedding: list[float],
    user_id: uuid.UUID,
    db: AsyncSession,
    threshold: float = DEDUP_COSINE_THRESHOLD,
    limit: int = 5,
) -> list[dict]:
    """Find active memories with dense cosine similarity strictly above `threshold`."""
    return await find_similar_memories_cosine(
        content=content,
        dense_embedding=dense_embedding,
        user_id=user_id,
        db=db,
        threshold=threshold,
        limit=limit,
    )


def db_memory_to_memory(db_memory: MemoryModel) -> Memory:
    return Memory(
        id=db_memory.id,
        content=db_memory.content,
        summary_long=db_memory.summary_long,
        memory_type=db_memory.memory_type.value if isinstance(db_memory.memory_type, MemoryType) else str(db_memory.memory_type),
        kind=db_memory.kind.value if isinstance(db_memory.kind, MemoryKind) else str(db_memory.kind),
        memory_category=db_memory.memory_category,
        source=db_memory.source.value if isinstance(db_memory.source, MemorySource) else str(db_memory.source),
        conversation_id=db_memory.conversation_id,
        user_id=db_memory.user_id,
        importance_score=db_memory.importance_score,
        confidence=db_memory.confidence,
        access_count=db_memory.access_count,
        tags=list(db_memory.tags or []),
        valid_from=db_memory.valid_from,
        valid_to=db_memory.valid_to,
        superseded_by_id=db_memory.superseded_by_id,
        superseded_at=db_memory.superseded_at,
        last_accessed_at=db_memory.last_accessed_at,
        created_at=db_memory.created_at,
        updated_at=db_memory.updated_at,
    )


def _resolve_kind(memory: MemoryCreate) -> MemoryKind:
    if memory.kind:
        return MemoryKind(memory.kind)
    if memory.memory_category == "event":
        return MemoryKind.EPISODIC
    return MemoryKind.SEMANTIC


def _resolve_source(memory: MemoryCreate) -> MemorySource:
    if memory.source:
        return MemorySource(memory.source)
    if memory.memory_type == "explicit":
        return MemorySource.MANUAL
    return MemorySource.CHAT


async def create_memory(
    memory: MemoryCreate,
    dense_embedding: list[float],
    user_id: uuid.UUID,
    db: AsyncSession,
    bypass_similarity_check: bool = False,
    commit: bool = True,
    exclude_duplicate_ids: list[uuid.UUID] | None = None,
) -> dict:
    """
    Create a memory in Postgres (including pgvector HALFVEC embedding + auto TSVECTOR).
    Deduplicates facts/preferences via exact match + exact dense cosine similarity (> 0.90).
    """
    should_deduplicate = not bypass_similarity_check and memory.memory_category != "event"
    if should_deduplicate:
        exact_match = await db_get_memory_by_content(memory.content, user_id, db)
        if exact_match:
            return {
                "memory": db_memory_to_memory(exact_match),
                "is_duplicate": True,
                "duplicate_type": "exact",
            }
        similar_memories = await check_similar_memories(
            memory.content,
            dense_embedding,
            user_id=user_id,
            db=db,
            limit=5 + len(exclude_duplicate_ids or []),
        )
        if exclude_duplicate_ids:
            similar_memories = [m for m in similar_memories if m["id"] not in exclude_duplicate_ids]
        if similar_memories:
            db_similar = await db_get_memory_by_id(similar_memories[0]["id"], user_id, db)
            return {
                "memory": db_memory_to_memory(db_similar),
                "is_duplicate": True,
                "duplicate_type": "semantic",
            }

    model = MemoryModel(
        user_id=user_id,
        conversation_id=memory.conversation_id,
        content=memory.content,
        summary_long=memory.summary_long,
        embedding=dense_embedding,
        memory_type=MemoryType(memory.memory_type),
        kind=_resolve_kind(memory),
        memory_category=memory.memory_category,
        source=_resolve_source(memory),
        tags=list(memory.tags or []),
        importance_score=memory.importance_score,
        confidence=memory.confidence,
        valid_from=memory.valid_from or datetime.now(timezone.utc),
        valid_to=memory.valid_to,
    )
    db_memory = await db_create_memory(model, db, commit=commit)
    return {
        "memory": db_memory_to_memory(db_memory),
        "is_duplicate": False,
        "duplicate_type": None,
    }


async def get_memory_by_query(
    query: str,
    dense_query_vector: list[float],
    user_id: uuid.UUID,
    db: AsyncSession,
    limit: int = 15,
    top_n: int = 10,
    filters: SearchFilters | None = None,
    touch_accessed: bool = True,
    include_graph_expansion: bool = True,
) -> List[dict]:
    """Run hybrid dense+BM25/FTS SQL RRF search + Jina reranking and return full Memory schemas."""
    ranked = await hybrid_search_and_rerank(
        query=query,
        dense_query_vector=dense_query_vector,
        user_id=user_id,
        db=db,
        limit=limit,
        top_n=top_n,
        filters=filters,
    )
    if not ranked:
        return []

    now = datetime.now(timezone.utc)
    memories = [
        {
            "memory": db_memory_to_memory(item["memory"]),
            "similarity": item["similarity"],
            "composite_score": compute_composite_score(item["memory"], item["similarity"], now),
            "rrf_score": item.get("rrf_score", 0.0),
        }
        for item in ranked
    ]

    memories.sort(key=lambda x: x["composite_score"], reverse=True)
    if include_graph_expansion and memories:
        # Seed from the top high-relevance direct matches (fallback to #1 match)
        seed_ids = [item["memory"].id for item in memories[:2] if item["similarity"] >= 0.15] or [
            memories[0]["memory"].id
        ]
        by_id = {item["memory"].id: item for item in memories}
        neighbors = await expand_memories_via_graph(
            seed_ids, user_id, db, filters=filters,
        )
        top_score = memories[0]["composite_score"]
        for neighbor in neighbors:
            score = top_score * (0.72 ** neighbor["hop_distance"])
            neighbor_mem = db_memory_to_memory(neighbor["memory"])
            existing = by_id.get(neighbor_mem.id)
            if existing is not None:
                if score > existing["composite_score"]:
                    existing["composite_score"] = score
                existing["via_graph"] = True
                existing["graph_score"] = score
                existing["hop_distance"] = neighbor["hop_distance"]
            else:
                entry = {
                    **neighbor,
                    "memory": neighbor_mem,
                    "via_graph": True,
                    "graph_score": score,
                    "composite_score": score,
                    # Graph neighbors have no raw reranker score.
                    "similarity": 0.0,
                    "rrf_score": 0.0,
                }
                memories.append(entry)
                by_id[neighbor_mem.id] = entry
        memories.sort(key=lambda x: x["composite_score"], reverse=True)

    if touch_accessed:
        try:
            await db_touch_memories_accessed([m["memory"].id for m in memories], user_id, db)
        except Exception:
            # Never fail retrieval if touch telemetry fails
            pass

    return memories


async def update_memory(
    memory_id: uuid.UUID,
    memory: MemoryUpdate,
    dense_embedding: Optional[list[float]],
    user_id: uuid.UUID,
    db: AsyncSession,
    commit: bool = True,
) -> Memory:
    """Update a memory atomically in Postgres (including optional new embedding and supersession timestamp)."""
    updates = memory.model_dump(exclude_unset=True)
    if "kind" in updates and updates["kind"] is not None:
        updates["kind"] = MemoryKind(updates["kind"])
    if "source" in updates and updates["source"] is not None:
        updates["source"] = MemorySource(updates["source"])
    if dense_embedding is not None:
        updates["embedding"] = dense_embedding
    if "superseded_by_id" in updates:
        if updates["superseded_by_id"] is not None and "superseded_at" not in updates:
            updates["superseded_at"] = datetime.now(timezone.utc)
        elif updates["superseded_by_id"] is None:
            updates["superseded_at"] = None

    updated = await db_update_memory(memory_id, user_id, db, commit=commit, **updates)
    return db_memory_to_memory(updated)


async def delete_memory(
    memory_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
    commit: bool = True,
) -> MemoryModel:
    return await db_delete_memory(memory_id, user_id, db, commit=commit)


async def discard_mutation_job(
    job_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
) -> dict:
    """
    Deterministic single-transaction ACID rollback of a completed mutation job using
    recorded before_memory_ids and after_memory_ids.
    """
    result = await db.execute(
        select(MemoryMutationQueueModel).where(
            MemoryMutationQueueModel.id == job_id,
            MemoryMutationQueueModel.user_id == user_id,
        ).with_for_update().execution_options(populate_existing=True)
    )
    job = result.scalar_one_or_none()
    if job is None:
        raise LookupError("Job not found")
    if job.status == "discarded":
        return {"message": "Mutation already discarded", "job_id": str(job_id)}
    if job.status != "done":
        raise ValueError("Only completed mutation jobs can be discarded")

    before_ids = list(job.before_memory_ids or [])
    after_ids = list(job.after_memory_ids or [])

    try:
        # 1. Restore all superseded memories back to active
        for old_id in before_ids:
            try:
                old = await db_get_memory_by_id(old_id, user_id, db)
                if old.superseded_by_id not in after_ids:
                    continue
                if old.valid_to is not None and old.valid_to == old.superseded_at:
                    previous = job.payload.get("previous_valid_to", {}).get(str(old_id))
                    old.valid_to = datetime.fromisoformat(previous) if previous else None
                await db_update_memory(
                    old_id,
                    user_id,
                    db,
                    commit=False,
                    superseded_by_id=None,
                    superseded_at=None,
                )
            except ValueError:
                pass

        # 2. Delete all newly created memories from this mutation
        for new_id in after_ids:
            try:
                await db_delete_memory(new_id, user_id, db, commit=False)
            except ValueError:
                pass

        # 3. Mark mutation job discarded in the same transaction
        await db_mark_mutation_discarded(job_id, db, commit=False)
        await db.commit()
        return {"message": "Mutation discarded successfully", "job_id": str(job_id)}
    except Exception:
        await db.rollback()
        raise
