from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from unittest.mock import AsyncMock, patch

import pytest

from app.database import normalize_async_database_url
from app.models import MemoryCreate, MemoryUpdate
from app.services.db_service import (
    db_claim_next_mutation_job,
    db_enqueue_memory_mutation,
    db_get_all_memories,
    db_get_memory_by_id,
    db_get_memory_history,
    db_mark_mutation_done,
    db_mark_mutation_failed,
    db_reap_stale_mutation_jobs,
)
from app.services.graph_service import GraphExtractionOutput
from app.services.llm_service import apply_memory_action
from app.services.memory_service import (
    check_similar_memories,
    create_memory,
    discard_mutation_job,
    get_memory_by_query,
    update_memory,
)
from app.services.search_service import SearchFilters
from app.state_models import ReflectionOutput
from app.utils.ids import uuid7
from tests.conftest import make_unit_vector


# ---------------------------------------------------------------------------
# Fast unit tests (zero external DB / network required)
# ---------------------------------------------------------------------------


def test_uuid7_is_rfc9562_and_time_ordered():
    first = uuid7()
    second = uuid7()
    assert first.version == 7
    assert second.version == 7
    assert (first.bytes[8] & 0xC0) == 0x80
    assert first != second
    # Timestamp prefix (top 48 bits) is non-decreasing
    assert first.bytes[:6] <= second.bytes[:6]


def test_normalize_async_database_url_neon_ssl_and_query_strip():
    raw = "postgresql://user:pass@ep-cool.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
    url, connect_args = normalize_async_database_url(raw)
    assert url == "postgresql+asyncpg://user:pass@ep-cool.us-east-2.aws.neon.tech/neondb"
    assert connect_args == {"ssl": True, "statement_cache_size": 0}


def test_normalize_async_database_url_local_plain():
    raw = "postgresql+asyncpg://postgres:postgres@localhost:5433/coherence"
    url, connect_args = normalize_async_database_url(raw)
    assert url == raw
    assert connect_args == {}


async def test_check_similar_memories_delegates_to_cosine_search():
    expected = [{"id": uuid7(), "content": "Loves hiking", "similarity": 0.94}]
    with patch("app.services.memory_service.find_similar_memories_cosine", new=AsyncMock(return_value=expected)) as mock:
        res = await check_similar_memories("Enjoys hiking", [0.1, 0.2], user_id=uuid7(), db=AsyncMock())
    assert res == expected
    mock.assert_awaited_once()


# ---------------------------------------------------------------------------
# Real Postgres 16 + pgvector integration tests (run when TEST_DATABASE_URL set)
# ---------------------------------------------------------------------------


async def test_create_memory_persists_category_kind_source_and_deduplicates_by_cosine(db_session, test_user):
    vec_a = make_unit_vector(0)
    # Cosine similarity ~ 0.95 with vec_a: cos(atan(0.32)) ≈ 0.952 > 0.90
    vec_near = make_unit_vector(0, secondary_index=1, secondary_weight=0.32)
    # Cosine similarity ~ 0.707 with vec_a: <= 0.90
    vec_far = make_unit_vector(0, secondary_index=2, secondary_weight=1.0)

    r1 = await create_memory(
        MemoryCreate(
            content="User prefers pour-over coffee in the morning",
            memory_type="implicit",
            memory_category="preference",
            tags=["coffee", "morning"],
            importance_score=8.0,
        ),
        vec_a,
        test_user.id,
        db_session,
    )
    assert r1["is_duplicate"] is False
    mem1 = r1["memory"]
    assert mem1.memory_category == "preference"
    assert mem1.kind == "semantic"
    assert mem1.source == "chat"
    assert mem1.importance_score == 8.0

    # Exact duplicate blocked
    r_exact = await create_memory(
        MemoryCreate(content="User prefers pour-over coffee in the morning", memory_type="implicit", memory_category="preference"),
        vec_a,
        test_user.id,
        db_session,
    )
    assert r_exact["is_duplicate"] is True
    assert r_exact["duplicate_type"] == "exact"

    # Semantic duplicate (> 0.90 cosine similarity) blocked
    r_sem = await create_memory(
        MemoryCreate(content="Loves drinking pour-over coffee each morning", memory_type="implicit", memory_category="preference"),
        vec_near,
        test_user.id,
        db_session,
    )
    assert r_sem["is_duplicate"] is True
    assert r_sem["duplicate_type"] == "semantic"
    assert r_sem["memory"].id == mem1.id

    # Distinct memory (<= 0.90 cosine similarity) created
    r_distinct = await create_memory(
        MemoryCreate(content="User likes hiking in Marin Headlands", memory_type="explicit", memory_category="preference"),
        vec_far,
        test_user.id,
        db_session,
    )
    assert r_distinct["is_duplicate"] is False
    assert r_distinct["memory"].source == "manual"

    # Event memories bypass semantic dedup even with identical vector
    r_event_1 = await create_memory(
        MemoryCreate(content="Completed a pull workout", memory_type="implicit", memory_category="event"),
        vec_a,
        test_user.id,
        db_session,
    )
    r_event_2 = await create_memory(
        MemoryCreate(content="Completed another pull workout", memory_type="implicit", memory_category="event"),
        vec_a,
        test_user.id,
        db_session,
    )
    assert r_event_1["is_duplicate"] is False
    assert r_event_2["is_duplicate"] is False
    assert r_event_1["memory"].kind == "episodic"


async def test_hybrid_search_rrf_filters_superseded_and_updates_access_telemetry(db_session, test_user, monkeypatch):
    # Force RRF fallback (skip live Jina API in tests)
    monkeypatch.delenv("JINA_API_KEY", raising=False)

    vec_sf = make_unit_vector(10)
    vec_ramen = make_unit_vector(20)
    now = datetime.now(timezone.utc)

    old_loc = (
        await create_memory(
            MemoryCreate(
                content="User lived in Austin Texas",
                memory_type="implicit",
                memory_category="fact",
                tags=["location"],
                valid_from=now - timedelta(days=365),
                valid_to=now - timedelta(days=30),
            ),
            vec_sf,
            test_user.id,
            db_session,
            bypass_similarity_check=True,
        )
    )["memory"]

    new_loc = (
        await create_memory(
            MemoryCreate(
                content="User lives in San Francisco Mission District",
                memory_type="implicit",
                memory_category="fact",
                tags=["location", "sf"],
                valid_from=now - timedelta(days=10),
            ),
            vec_sf,
            test_user.id,
            db_session,
            bypass_similarity_check=True,
        )
    )["memory"]

    # Supersede old location
    await update_memory(old_loc.id, MemoryUpdate(superseded_by_id=new_loc.id), None, test_user.id, db_session)

    ramen_mem = (
        await create_memory(
            MemoryCreate(
                content="User loves spicy vegetarian ramen",
                memory_type="explicit",
                memory_category="preference",
                tags=["food"],
            ),
            vec_ramen,
            test_user.id,
            db_session,
        )
    )["memory"]

    results = await get_memory_by_query(
        query="San Francisco Mission",
        dense_query_vector=vec_sf,
        user_id=test_user.id,
        db=db_session,
    )
    returned_ids = [r["memory"].id for r in results]
    assert new_loc.id in returned_ids
    assert old_loc.id not in returned_ids  # superseded excluded!
    assert results[0]["memory"].id == new_loc.id

    # Verify access telemetry was incremented
    refreshed = await db_get_memory_by_id(new_loc.id, test_user.id, db_session)
    assert refreshed.access_count >= 1
    assert refreshed.last_accessed_at is not None

    # Verify SearchFilters (category + tags)
    food_only = await get_memory_by_query(
        query="ramen",
        dense_query_vector=vec_ramen,
        user_id=test_user.id,
        db=db_session,
        filters=SearchFilters(memory_category="preference", tags=["food"]),
    )
    assert [r["memory"].id for r in food_only] == [ramen_mem.id]


async def test_apply_memory_action_merge_history_and_acid_discard_rollback(db_session, test_user):
    vec_1 = make_unit_vector(30)
    vec_2 = make_unit_vector(31)
    vec_merged = make_unit_vector(30, secondary_index=31, secondary_weight=0.5)

    m1 = (
        await create_memory(
            MemoryCreate(content="Works in ML.", memory_type="implicit", memory_category="fact"),
            vec_1,
            test_user.id,
            db_session,
        )
    )["memory"]
    m2 = (
        await create_memory(
            MemoryCreate(content="Interested in RAG and NLP.", memory_type="implicit", memory_category="preference"),
            vec_2,
            test_user.id,
            db_session,
        )
    )["memory"]

    merge_output = ReflectionOutput(
        action="merge",
        reasoning="Consolidate ML and NLP/RAG memories",
        memory_content="Works in ML with a focus on NLP and RAG systems.",
        target_memory_ids=[str(m1.id), str(m2.id)],
        memory_category="fact",
        tags=["ml", "nlp"],
    )

    job_id = await db_enqueue_memory_mutation(test_user.id, merge_output.model_dump(), db_session)
    claimed = await db_claim_next_mutation_job(db_session)
    assert claimed is not None and claimed.id == job_id

    with (
        patch("app.services.llm_service.embed_text", new=AsyncMock(return_value=vec_merged)),
        patch("app.services.llm_service.extract_graph_from_memory",
              new=AsyncMock(return_value=GraphExtractionOutput(entities=[], edges=[]))),
    ):
        before_ids, after_ids = await apply_memory_action(merge_output, db_session, test_user.id)
        await db_session.commit()

    assert set(before_ids) == {m1.id, m2.id}
    assert len(after_ids) == 1
    merged_id = after_ids[0]

    await db_mark_mutation_done(job_id, db_session, before_memory_ids=before_ids, after_memory_ids=after_ids)

    # Active memories should contain only the merged memory
    active_after_merge = await db_get_all_memories(test_user.id, db_session)
    assert [m.id for m in active_after_merge] == [merged_id]

    # Full lineage history connects m1, m2, and merged_id
    history = await db_get_memory_history(merged_id, test_user.id, db_session)
    assert {m.id for m in history} == {m1.id, m2.id, merged_id}

    # ACID Discard / Undo restores m1 and m2 and deletes merged_id
    discard_res = await discard_mutation_job(job_id, test_user.id, db_session)
    assert discard_res["message"] == "Mutation discarded successfully"

    active_after_discard = await db_get_all_memories(test_user.id, db_session)
    assert {m.id for m in active_after_discard} == {m1.id, m2.id}
    restored_m1 = await db_get_memory_by_id(m1.id, test_user.id, db_session)
    assert restored_m1.superseded_by_id is None
    assert restored_m1.superseded_at is None


async def test_mutation_queue_retry_backoff_and_stale_reaper(db_session, test_user):
    payload = ReflectionOutput(action="create", reasoning="test", memory_content="Test fact").model_dump()
    job_id = await db_enqueue_memory_mutation(test_user.id, payload, db_session)

    claimed = await db_claim_next_mutation_job(db_session)
    assert claimed is not None and claimed.status == "processing"

    # Simulate stale processing job (>300s old) and verify reaper resets it to pending
    claimed.started_at = datetime.now(timezone.utc) - timedelta(seconds=600)
    await db_session.commit()
    reaped = await db_reap_stale_mutation_jobs(db_session, stale_after_seconds=300)
    assert reaped >= 1

    # Re-claim and fail 3 times -> first 2 retry with backoff, 3rd marks failed
    for attempt in range(1, 4):
        job = await db_claim_next_mutation_job(db_session)
        assert job is not None
        await db_mark_mutation_failed(job.id, f"boom #{attempt}", db_session, max_retries=3)
        await db_session.refresh(job)
        if attempt < 3:
            assert job.status == "pending"
            assert job.retry_count == attempt
            assert job.next_retry_at is not None
            # Fast-forward backoff timer for test
            job.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            await db_session.commit()
        else:
            assert job.status == "failed"
            assert job.retry_count == 3
