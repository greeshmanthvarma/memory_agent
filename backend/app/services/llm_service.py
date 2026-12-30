"""
LLM services & background memory mutation worker (LangGraph/LangChain-free).

Chat execution is handled by `app.harness.HarnessRunner`; this module owns:
- Async post-turn reflection & Postgres mutation worker
- Conversation summarization, title generation, and context compaction helpers
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import logging
from typing import Any, AsyncIterator, Dict, List
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.db_models import MemoryModel, MemoryMutationQueueModel, UserModel
from app.harness.context import count_message_tokens
from app.harness.prompts import (
    REFLECTION_SYSTEM_PROMPT,
    REFLECTION_USER_TEMPLATE,
    build_summary_prompt,
    format_retrieval_results_for_prompt,
)
from app.harness.provider import LLMProvider, close_default_provider, get_default_provider
from app.harness.runner import HarnessRunner
from app.harness.types import (
    AgentMode,
    ReflectionBatchOutput,
    ReflectionInput,
    ReflectionOutput,
    RunConfig,
    RunEvent,
)
from app.models import MemoryCreate, MemoryUpdate, Message
from app.services.contradiction_service import (
    active_fact_conditions,
    detect_contradictions,
    find_candidate_conflicts,
)
from app.services.db_service import (
    db_claim_next_mutation_job,
    db_enqueue_memory_mutation,
    db_get_memory_by_id,
    db_mark_mutation_done,
    db_mark_mutation_failed,
    db_reap_stale_mutation_jobs,
)
from app.services.embedding_service import embed_text
from app.services.graph_service import extract_graph_from_memory, upsert_memory_graph
from app.services.memory_service import create_memory, update_memory
from app.utils.ids import parse_uuid

logger = logging.getLogger(__name__)

MUTATION_WORKER_POLL_SECONDS = 2.0
MUTATION_WORKER_IDLE_EXIT_SECONDS = 120.0
_mutation_worker_task: asyncio.Task | None = None
_mutation_worker_lock = asyncio.Lock()


async def close_llm_client() -> None:
    await close_default_provider()


# ---------------------------------------------------------------------------
# Background memory mutation worker
# ---------------------------------------------------------------------------


async def ensure_mutation_worker_running() -> None:
    """Start mutation worker lazily on demand."""
    global _mutation_worker_task
    async with _mutation_worker_lock:
        if _mutation_worker_task and not _mutation_worker_task.done():
            return
        _mutation_worker_task = asyncio.create_task(run_mutation_worker())
        logger.info("[mutation worker] Spawned on demand")


async def stop_mutation_worker() -> None:
    """Stop mutation worker gracefully on app shutdown."""
    global _mutation_worker_task
    async with _mutation_worker_lock:
        task = _mutation_worker_task
        _mutation_worker_task = None
    if not task:
        return
    if task.done():
        try:
            await task
        except Exception:
            pass
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception as exc:
        logger.warning("[mutation worker] stop failed: %s", exc)


async def enqueue_memory_action(
    db: AsyncSession,
    reflection_output: ReflectionOutput,
    user_id: uuid.UUID,
    trigger_run_id: uuid.UUID | None = None,
) -> None:
    """Enqueue a mutation job in Postgres for async processing."""
    if reflection_output.action == "none" or not reflection_output.memory_content:
        return
    payload = reflection_output.model_dump()
    await db_enqueue_memory_mutation(user_id, payload, db, trigger_run_id=trigger_run_id)
    await ensure_mutation_worker_running()


async def run_mutation_worker() -> None:
    """Claim and apply queued memory mutations; auto-exits after idle timeout."""
    try:
        async with AsyncSessionLocal() as session:
            await db_reap_stale_mutation_jobs(session)
    except Exception as exc:
        logger.warning("Failed to reap stale mutation jobs on worker start: %s", exc)

    idle_elapsed = 0.0
    while True:
        try:
            async with AsyncSessionLocal() as session:
                job = await db_claim_next_mutation_job(session)
            if job is None:
                idle_elapsed += MUTATION_WORKER_POLL_SECONDS
                if idle_elapsed >= MUTATION_WORKER_IDLE_EXIT_SECONDS:
                    break
                await asyncio.sleep(MUTATION_WORKER_POLL_SECONDS)
                continue

            idle_elapsed = 0.0
            try:
                output = ReflectionOutput.model_validate(job.payload)
                conv_uuid = parse_uuid(output.conversation_id) if output.conversation_id else None
                async with AsyncSessionLocal() as session:
                    try:
                        before_ids, after_ids = await apply_memory_action(
                            output,
                            session,
                            job.user_id,
                            conv_uuid,
                            job_id=job.id,
                        )
                        # Commit the write and its undo record together.
                        await db_mark_mutation_done(
                            job.id,
                            session,
                            before_memory_ids=before_ids,
                            after_memory_ids=after_ids,
                        )
                    except Exception:
                        await session.rollback()
                        raise
            except Exception as exc:
                logger.warning("[mutation worker] FAILED job_id=%s error=%s", job.id, exc)
                try:
                    async with AsyncSessionLocal() as session:
                        await db_mark_mutation_failed(job.id, str(exc), session)
                except Exception as mark_err:
                    logger.warning("[mutation worker] failed to mark job %s failed: %s", job.id, mark_err)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("[mutation worker] loop error: %s", exc)
            await asyncio.sleep(MUTATION_WORKER_POLL_SECONDS)


# ---------------------------------------------------------------------------
# Reflection & atomic mutation application
# ---------------------------------------------------------------------------


async def reflection(input: ReflectionInput) -> None:
    """Analyze a completed turn via structured output and enqueue any memory mutation."""
    try:
        provider = get_default_provider()
        memory_context = format_retrieval_results_for_prompt(input.retrieval_results)
        user_prompt = REFLECTION_USER_TEMPLATE.format(
            user_message=input.user_message,
            assistant_response=input.assistant_response,
            memory_context=memory_context,
        )
        if input.online_memory_changes:
            user_prompt += "\n\nCommitted memory changes for this turn:\n" + "\n".join(input.online_memory_changes)
        response, _usage = await provider.parse_structured(
            instructions=REFLECTION_SYSTEM_PROMPT,
            user_input=user_prompt,
            response_model=ReflectionBatchOutput,
        )
        async with AsyncSessionLocal() as session:
            for action in response.actions:
                if action.action == "none" or not action.memory_content:
                    continue
                action.conversation_id = str(input.conversation_id)
                await enqueue_memory_action(
                    session, action, input.user_id, trigger_run_id=input.trigger_run_id,
                )
    except Exception as exc:
        logger.exception("[reflection] Reflection/mutation failed: %s", exc)
        raise Exception(f"Error reflecting: {exc}") from exc


async def apply_memory_action(
    reflection: ReflectionOutput,
    db: AsyncSession,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID | None = None,
    provider: LLMProvider | None = None,
    job_id: uuid.UUID | None = None,
) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
    """
    Apply a reflection mutation within the caller's AsyncSession transaction (no intermediate commits).
    Returns (before_memory_ids, after_memory_ids) for deterministic audit/rollback.
    """
    if reflection.action == "none" or not reflection.memory_content:
        return [], []

    valid_ids: list[uuid.UUID] = []
    for raw in reflection.target_memory_ids if reflection.action in ("update", "merge") else []:
        raw_str = str(raw).strip()
        if not raw_str:
            continue
        try:
            target_uuid = parse_uuid(raw_str)
            target = await db_get_memory_by_id(target_uuid, user_id, db)
            if target.superseded_by_id is None and target.archived_at is None and target_uuid not in valid_ids:
                valid_ids.append(target_uuid)
        except ValueError:
            logger.info("[reflection] Skipping invalid target id=%s for user_id=%s", raw_str, user_id)

    if reflection.action == "update" and len(valid_ids) != 1:
        return [], []
    if reflection.action == "merge" and len(valid_ids) < 2:
        return [], []

    dense_embedding = await embed_text(reflection.memory_content)
    conflicts: list[MemoryModel] = []
    if (reflection.action == "create" and reflection.memory_category != "event"
            and reflection.kind != "episodic"):
        try:
            async with db.begin_nested():
                candidates = await find_candidate_conflicts(
                    reflection.memory_content, dense_embedding, user_id, db,
                )
                decision = await detect_contradictions(reflection.memory_content, candidates, provider)
                if decision.has_contradiction and decision.resolution == "supersede":
                    requested = set(decision.conflicting_memory_ids)
                    ids = [c["id"] for c in candidates if str(c["id"]) in requested]
                    # Recheck ownership and validity after the model call, under lock.
                    conflicts = list(await db.scalars(
                        select(MemoryModel)
                        .where(*active_fact_conditions(user_id), MemoryModel.id.in_(ids))
                        .order_by(MemoryModel.id).with_for_update()
                        .execution_options(populate_existing=True)
                    ))
        except Exception:
            conflicts = []
            logger.warning("Skipping failed contradiction check", exc_info=True)

    memory_create = MemoryCreate(
        content=reflection.memory_content,
        memory_type="implicit",
        memory_category=reflection.memory_category,
        importance_score=reflection.importance_score,
        kind=reflection.kind,
        source="chat",
        tags=reflection.tags or [],
        conversation_id=conversation_id,
    )
    bypass_dedup = reflection.action in ("update", "merge")
    result = await create_memory(
        memory_create,
        dense_embedding,
        user_id,
        db,
        bypass_similarity_check=bypass_dedup,
        exclude_duplicate_ids=[m.id for m in conflicts],
        commit=False,
    )
    if result["is_duplicate"]:
        return [], []

    new_memory_id: uuid.UUID = result["memory"].id
    if conflicts:
        closed_at = datetime.now(timezone.utc)
        # Preserve scheduled expirations in the job JSON without a schema change.
        previous = {str(m.id): m.valid_to.isoformat() for m in conflicts if m.valid_to}
        if previous and job_id:
            job = await db.get(MemoryMutationQueueModel, job_id)
            if job and job.user_id == user_id:
                job.payload = {**job.payload, "previous_valid_to": previous}
        for old in conflicts:
            old.superseded_by_id = new_memory_id
            old.superseded_at = old.valid_to = closed_at
        await db.flush()
        valid_ids = [m.id for m in conflicts]
    else:
        for target_id in valid_ids:
            await update_memory(
                target_id, MemoryUpdate(superseded_by_id=new_memory_id), None,
                user_id, db, commit=False,
            )

    try:
        extraction = await extract_graph_from_memory(reflection.memory_content, provider)
        if extraction.entities or extraction.edges:
            # An invalid graph write must not poison the outer memory transaction.
            async with db.begin_nested():
                await upsert_memory_graph(new_memory_id, user_id, extraction, db)
    except Exception:
        logger.warning("Skipping failed memory graph extraction", exc_info=True)

    return valid_ids, [new_memory_id]


# ---------------------------------------------------------------------------
# Chat turn entry point (delegates to HarnessRunner)
# ---------------------------------------------------------------------------


async def run_chat_turn(
    *,
    user: UserModel,
    conversation_id: uuid.UUID,
    user_message: str,
    mode: AgentMode = "pipeline",
    state_out: dict[str, Any] | None = None,
) -> AsyncIterator[RunEvent]:
    runner = HarnessRunner()
    config = RunConfig(
        user_id=user.id,
        conversation_id=conversation_id,
        user_message=user_message,
        mode=mode,
    )
    async for event in runner.run(config, state_out=state_out):
        yield event


# ---------------------------------------------------------------------------
# Conversation summarization, titles, and token helpers
# ---------------------------------------------------------------------------


async def summarize_conversation(messages: List[Message]) -> dict:
    try:
        formatted = "\n".join(f"role:{m.role}, content:{m.content}" for m in messages)
        prompt = build_summary_prompt(formatted)
        raw_text, _usage = await get_default_provider().generate_text(
            instructions=prompt,
            user_input="Extract the summary JSON now.",
        )
        return json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise Exception(f"Error parsing JSON response: {exc}") from exc
    except Exception as exc:
        raise Exception(f"Error summarizing conversation: {exc}") from exc


async def get_title(first_message: str) -> str:
    try:
        title, _usage = await get_default_provider().generate_text(
            instructions="Generate a concise 4-6 word title for a conversation. Return only the title, no punctuation.",
            user_input=first_message,
        )
        return title.strip()
    except Exception as exc:
        raise Exception(f"Error generating title: {exc}") from exc


def count_conversation_tokens(messages: List[Message]) -> int:
    formatted = [{"role": m.role, "content": m.content} for m in messages]
    return count_message_tokens(formatted)


async def compact_conversation(messages: List[Message]) -> str:
    formatted = [{"role": m.role, "content": m.content} for m in messages]
    summary, _usage = await get_default_provider().summarize_for_compaction(formatted)
    return summary
