from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db_models import ConversationModel, MemoryModel, MemoryMutationQueueModel
from app.harness.types import ReflectionBatchOutput, ReflectionInput, ReflectionOutput
from app.services import llm_service
from app.services.db_service import db_mark_mutation_done
from app.services.memory_service import discard_mutation_job
from app.utils.ids import uuid7
from tests.conftest import make_unit_vector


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
