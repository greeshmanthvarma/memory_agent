from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db_models import ConversationModel, MemoryModel, MemoryMutationQueueModel
from app.harness.runner import HarnessRunner
from app.harness.types import QueryAnalysisOutput, ReflectionBatchOutput, ReflectionInput, ReflectionOutput, RunConfig
from app.models import MemoryCreate
from app.services.scoring_service import compute_composite_score
from app.services import llm_service
from app.services.contradiction_service import ContradictionCheckOutput, detect_contradictions
from app.services.db_service import db_enqueue_memory_mutation, db_mark_mutation_done
from app.services.memory_service import create_memory, discard_mutation_job, get_memory_by_query
from app.utils.ids import uuid7
from tests.conftest import make_unit_vector
from tests.test_harness import FakeProvider


def test_legacy_reflection_and_importance_bounds():
    legacy = {"action": "create", "reasoning": "new fact", "memory_content": "Likes tea"}
    action = ReflectionOutput.model_validate(legacy)
    assert (action.importance_score, action.kind) == (5.0, None)
    assert ReflectionOutput(**legacy, importance_score=-2).importance_score == 1
    assert ReflectionOutput(**legacy, importance_score=11).importance_score == 10


async def test_atomic_reflection_jobs_and_independent_discard(db_session, test_user, monkeypatch):
    conversation = ConversationModel(user_id=test_user.id)
    db_session.add(conversation)
    await db_session.commit()
    run_id = uuid7()
    provider = AsyncMock()
    provider.parse_structured.return_value = (ReflectionBatchOutput(actions=[
        ReflectionOutput(action="create", reasoning="identity", memory_content="Lives in Seattle",
                         kind="core", importance_score=9),
        ReflectionOutput(action="none", reasoning="small talk"),
        ReflectionOutput(action="create", reasoning="instruction", memory_content="Use metric units",
                         kind="procedural", importance_score=7),
    ]), None)
    monkeypatch.setattr(llm_service, "get_default_provider", lambda: provider)
    monkeypatch.setattr(llm_service, "AsyncSessionLocal", async_sessionmaker(db_session.bind, expire_on_commit=False))
    monkeypatch.setattr(llm_service, "ensure_mutation_worker_running", AsyncMock())
    monkeypatch.setattr(llm_service, "embed_text", AsyncMock(side_effect=[make_unit_vector(1), make_unit_vector(2)]))
    await llm_service.reflection(ReflectionInput(
        user_id=test_user.id, user_message="I live in Seattle. Use metric units.",
        assistant_response="OK", retrieval_results=[], conversation_id=conversation.id,
        trigger_run_id=run_id,
    ))
    assert provider.parse_structured.call_args.kwargs["response_model"] is ReflectionBatchOutput
    jobs = (await db_session.scalars(select(MemoryMutationQueueModel).where(
        MemoryMutationQueueModel.trigger_run_id == run_id
    ))).all()
    assert len(jobs) == 2
    for job in jobs:
        action = ReflectionOutput.model_validate(job.payload)
        assert action.conversation_id == str(conversation.id)
        before, after = await llm_service.apply_memory_action(action, db_session, test_user.id, conversation.id)
        assert before == [] and len(after) == 1
        await db_mark_mutation_done(job.id, db_session, before, after)
        row = await db_session.get(MemoryModel, after[0])
        assert (row.kind.value, row.importance_score) == (action.kind, action.importance_score)

    await discard_mutation_job(jobs[0].id, test_user.id, db_session)
    assert await db_session.get(MemoryModel, jobs[0].after_memory_ids[0]) is None
    assert await db_session.get(MemoryModel, jobs[1].after_memory_ids[0]) is not None


def test_decay_reinforcement_and_durable_floor():
    now = datetime.now(timezone.utc)

    def score(**changes):
        fields = dict(created_at=now - timedelta(days=90), last_accessed_at=None,
                      memory_type="implicit", kind="semantic", access_count=0, importance_score=5)
        return compute_composite_score(SimpleNamespace(**(fields | changes)), 0.6, now)

    assert score() < score(access_count=10) < score(last_accessed_at=now)
    assert score() < score(importance_score=9)
    for durable in [dict(memory_type="explicit"), dict(kind="core"), dict(kind="procedural")]:
        assert score(**durable) > score(access_count=10)


async def test_composite_order_preserves_raw_relevance(db_session, test_user, monkeypatch):
    rows = []
    for i, importance in enumerate([1, 10]):
        result = await create_memory(MemoryCreate(content=str(i), importance_score=importance),
                                     make_unit_vector(i), test_user.id, db_session)
        rows.append(await db_session.get(MemoryModel, result["memory"].id))
    monkeypatch.setattr("app.services.memory_service.hybrid_search_and_rerank", AsyncMock(return_value=[
        {"memory": rows[0], "similarity": 0.8}, {"memory": rows[1], "similarity": 0.7},
    ]))
    hits = await get_memory_by_query("query", make_unit_vector(0), test_user.id, db_session)
    assert [item["similarity"] for item in hits] == [0.7, 0.8]
    assert hits[0]["composite_score"] > hits[1]["composite_score"]


@pytest.mark.parametrize("mode", ["agentic", "pipeline"])
async def test_pinned_profile_in_both_modes(mode, db_session, test_user):
    for i, (content, kind) in enumerate([("Use metric", "procedural"), ("Lives in Seattle", "core"),
                                          ("Other fact", "semantic"), ("Expired fact", "core")]):
        memory = MemoryCreate(content=content, kind=kind, importance_score=5+i,
                              valid_to=datetime.now(timezone.utc) if i == 3 else None)
        await create_memory(memory, make_unit_vector(i), test_user.id, db_session)
    provider = FakeProvider(qa_responses=[QueryAnalysisOutput(intent="general_knowledge")])
    provider.create_tool_turn = AsyncMock(wraps=provider.create_tool_turn)
    provider.stream_text = Mock(wraps=provider.stream_text)
    runner = HarnessRunner(provider=provider, record_trace=False,
                           session_factory=async_sessionmaker(db_session.bind, expire_on_commit=False))
    cfg = RunConfig(user_id=test_user.id, conversation_id=uuid7(), user_message="Hello", mode=mode)
    events = [event async for event in runner.run(cfg)]
    assert events[-1].event == "run_completed"
    call = provider.create_tool_turn if mode == "agentic" else provider.stream_text
    prompt = call.call_args.kwargs["instructions"]
    assert "Core user profile & preferences" in prompt
    assert prompt.index("Lives in Seattle") < prompt.index("Use metric")
    assert "Other fact" not in prompt and "Expired fact" not in prompt


async def test_no_candidates_skips_contradiction_provider():
    provider = AsyncMock()
    result = await detect_contradictions("Lives in Portland", [], provider)
    assert not result.has_contradiction
    provider.parse_structured.assert_not_awaited()


@pytest.mark.parametrize("scheduled", [False, True])
async def test_contradiction_closes_only_candidate_and_undo_restores_validity(
    db_session, test_user, monkeypatch, scheduled,
):
    uid = test_user.id
    expiration = datetime.now(timezone.utc) + timedelta(days=10) if scheduled else None
    vector = make_unit_vector(8)
    old = (await create_memory(MemoryCreate(content="Lives in Austin", valid_to=expiration),
                               vector, uid, db_session))["memory"]
    unrelated = (await create_memory(MemoryCreate(content="Likes jazz"),
                                     make_unit_vector(9), uid, db_session))["memory"]
    action = ReflectionOutput(action="create", reasoning="moved", memory_content="Lives in Boston")
    job_id = await db_enqueue_memory_mutation(uid, action.model_dump(), db_session)
    provider = AsyncMock()
    provider.parse_structured.return_value = (ContradictionCheckOutput(
        has_contradiction=True, resolution="supersede", reasoning="new home",
        conflicting_memory_ids=[str(old.id), str(unrelated.id), "invalid"],
    ), None)
    # Even near-identical embeddings must allow a confirmed correction through dedup.
    monkeypatch.setattr(llm_service, "embed_text", AsyncMock(return_value=vector))
    before, after = await llm_service.apply_memory_action(action, db_session, uid,
                                                          provider=provider, job_id=job_id)
    assert before == [old.id] and len(after) == 1
    await db_mark_mutation_done(job_id, db_session, before, after)
    db_session.expire_all()
    row = await db_session.get(MemoryModel, old.id)
    assert row.superseded_by_id == after[0]
    assert row.valid_to == row.superseded_at and row.valid_to is not None
    assert (await db_session.get(MemoryModel, unrelated.id)).superseded_by_id is None
    await discard_mutation_job(job_id, uid, db_session)
    await db_session.refresh(row)
    assert row.superseded_at is row.superseded_by_id is None
    assert row.valid_to == expiration
    assert await db_session.get(MemoryModel, after[0]) is None


async def test_contradiction_provider_failure_does_not_abort_creation(db_session, test_user, monkeypatch):
    await create_memory(MemoryCreate(content="Likes jazz"), make_unit_vector(1), test_user.id, db_session)
    action = ReflectionOutput(action="create", reasoning="new", memory_content="Likes blues")
    provider = AsyncMock()
    provider.parse_structured.side_effect = RuntimeError("offline")
    monkeypatch.setattr(llm_service, "embed_text", AsyncMock(return_value=make_unit_vector(1, 2, 1)))
    before, after = await llm_service.apply_memory_action(action, db_session, test_user.id, provider=provider)
    provider.parse_structured.assert_awaited_once()
    assert not before and len(after) == 1
