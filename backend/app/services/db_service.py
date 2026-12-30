from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import uuid

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func

from app.db_models import (
    ConversationModel,
    MemoryKind,
    MemoryModel,
    MemoryMutationQueueModel,
    MessageModel,
)

logger = logging.getLogger(__name__)

MAX_MUTATION_RETRIES = 3


async def db_create_memory(memory: MemoryModel, db: AsyncSession, commit: bool = True) -> MemoryModel:
    try:
        db.add(memory)
        if commit:
            await db.commit()
            await db.refresh(memory)
        else:
            await db.flush()
            await db.refresh(memory)
        return memory
    except Exception as e:
        if commit:
            await db.rollback()
        raise Exception(f"Error creating memory: {e}") from e


async def db_get_all_memories(user_id: uuid.UUID, db: AsyncSession) -> list[MemoryModel]:
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(MemoryModel)
        .where(
            MemoryModel.user_id == user_id,
            MemoryModel.superseded_by_id.is_(None),
            MemoryModel.archived_at.is_(None),
            or_(
                MemoryModel.kind == MemoryKind.EPISODIC,
                MemoryModel.valid_to.is_(None),
                MemoryModel.valid_to > now,
            ),
        )
        .order_by(MemoryModel.created_at.desc())
    )
    return list(result.scalars().all())


async def db_get_core_profile_memories(
    user_id: uuid.UUID, db: AsyncSession, limit: int = 8,
) -> list[MemoryModel]:
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(MemoryModel)
        .where(
            MemoryModel.user_id == user_id,
            MemoryModel.superseded_by_id.is_(None),
            MemoryModel.valid_from <= now,
            or_(MemoryModel.valid_to.is_(None), MemoryModel.valid_to > now),
            MemoryModel.kind.in_([MemoryKind.CORE, MemoryKind.PROCEDURAL]),
        )
        .order_by(MemoryModel.importance_score.desc(), MemoryModel.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def db_get_memory_by_id(memory_id: uuid.UUID, user_id: uuid.UUID, db: AsyncSession) -> MemoryModel:
    result = await db.execute(
        select(MemoryModel).where(
            MemoryModel.id == memory_id,
            MemoryModel.user_id == user_id,
        )
    )
    memory = result.scalar_one_or_none()
    if not memory:
        raise ValueError(f"Memory with id {memory_id} not found in the database")
    return memory


async def db_get_memory_history(memory_id: uuid.UUID, user_id: uuid.UUID, db: AsyncSession) -> list[MemoryModel]:
    """
    Return all memory versions connected through superseded_by_id for a given memory.
    Includes both older and newer linked versions; sorted oldest -> newest.
    """
    seed = await db_get_memory_by_id(memory_id, user_id, db)
    seen_ids = {seed.id}
    collected = {seed.id: seed}
    frontier_ids = {seed.id}

    while frontier_ids:
        result = await db.execute(
            select(MemoryModel).where(
                MemoryModel.user_id == user_id,
                or_(
                    MemoryModel.id.in_(frontier_ids),
                    MemoryModel.superseded_by_id.in_(frontier_ids),
                ),
            )
        )
        rows = result.scalars().all()
        next_frontier = set()
        for row in rows:
            if row.id not in collected:
                collected[row.id] = row
            if row.id not in seen_ids:
                seen_ids.add(row.id)
                next_frontier.add(row.id)
            if row.superseded_by_id and row.superseded_by_id not in seen_ids:
                seen_ids.add(row.superseded_by_id)
                next_frontier.add(row.superseded_by_id)
        frontier_ids = next_frontier

    return sorted(collected.values(), key=lambda m: (m.created_at, m.id))


async def db_update_memory(
    memory_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
    commit: bool = True,
    **updates,
) -> MemoryModel:
    try:
        db_memory = await db_get_memory_by_id(memory_id, user_id, db)
        for key, value in updates.items():
            if hasattr(db_memory, key):
                setattr(db_memory, key, value)
        if commit:
            await db.commit()
            await db.refresh(db_memory)
        else:
            await db.flush()
            await db.refresh(db_memory)
        return db_memory
    except ValueError:
        raise
    except Exception as e:
        if commit:
            await db.rollback()
        raise Exception(f"Error updating memory {memory_id}: {e}") from e


async def db_get_memory_by_content(
    content: str,
    user_id: uuid.UUID,
    db: AsyncSession,
) -> MemoryModel | None:
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(MemoryModel).where(
            MemoryModel.content == content,
            MemoryModel.user_id == user_id,
            MemoryModel.superseded_by_id.is_(None),
            MemoryModel.archived_at.is_(None),
            or_(
                MemoryModel.kind == MemoryKind.EPISODIC,
                MemoryModel.valid_to.is_(None),
                MemoryModel.valid_to > now,
            ),
        ).limit(1)  # Separate events can legitimately have identical text.
    )
    return result.scalar_one_or_none()


async def db_touch_memories_accessed(
    memory_ids: list[uuid.UUID],
    user_id: uuid.UUID,
    db: AsyncSession,
) -> None:
    """Increment access_count and set last_accessed_at for retrieved memories."""
    if not memory_ids:
        return
    now = datetime.now(timezone.utc)
    await db.execute(
        update(MemoryModel)
        .where(
            MemoryModel.user_id == user_id,
            MemoryModel.id.in_(memory_ids),
        )
        .values(
            last_accessed_at=now,
            access_count=MemoryModel.access_count + 1,
        )
    )
    await db.commit()


async def db_delete_memory(
    memory_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
    commit: bool = True,
) -> MemoryModel:
    try:
        memory = await db_get_memory_by_id(memory_id, user_id, db)
        await db.delete(memory)
        if commit:
            await db.commit()
        else:
            await db.flush()
        return memory
    except ValueError:
        raise
    except Exception as e:
        if commit:
            await db.rollback()
        raise Exception(f"Error deleting memory by id {memory_id}: {e}") from e


async def db_create_conversation(conversation: ConversationModel, db: AsyncSession) -> ConversationModel:
    try:
        db.add(conversation)
        await db.commit()
        await db.refresh(conversation)
        return conversation
    except Exception as e:
        await db.rollback()
        raise Exception(f"Error creating conversation: {e}") from e


async def db_create_message(message: MessageModel, db: AsyncSession) -> MessageModel:
    try:
        db.add(message)
        await db.commit()
        await db.refresh(message)
        return message
    except Exception as e:
        await db.rollback()
        raise Exception(f"Error creating message: {e}") from e


async def db_get_conversation(conversation_id: uuid.UUID, user_id: uuid.UUID, db: AsyncSession) -> ConversationModel:
    result = await db.execute(
        select(ConversationModel).where(
            ConversationModel.id == conversation_id,
            ConversationModel.user_id == user_id,
        )
    )
    conversation = result.scalar_one_or_none()
    if not conversation:
        raise ValueError(f"Conversation with id {conversation_id} not found in the database")
    return conversation


async def db_get_conversation_messages(conversation_id: uuid.UUID, db: AsyncSession) -> list[MessageModel]:
    result = await db.execute(
        select(MessageModel)
        .where(MessageModel.conversation_id == conversation_id)
        .order_by(MessageModel.created_at)
    )
    return list(result.scalars().all())


async def db_get_all_conversations(user_id: uuid.UUID, db: AsyncSession) -> list[ConversationModel]:
    result = await db.execute(
        select(ConversationModel)
        .where(ConversationModel.user_id == user_id)
        .order_by(ConversationModel.updated_at.desc())
    )
    return list(result.scalars().all())


async def db_delete_conversation(conversation_id: uuid.UUID, user_id: uuid.UUID, db: AsyncSession) -> bool:
    conversation = await db_get_conversation(conversation_id, user_id, db)
    await db.delete(conversation)
    await db.commit()
    return True


async def db_update_conversation(
    conversation_id: uuid.UUID,
    title: str,
    user_id: uuid.UUID,
    db: AsyncSession,
) -> bool:
    conversation = await db_get_conversation(conversation_id, user_id, db)
    conversation.title = title
    await db.commit()
    await db.refresh(conversation)
    return True


# ---------------------------------------------------------------------------
# Mutation queue & audit ledger helpers
# ---------------------------------------------------------------------------


async def db_enqueue_memory_mutation(
    user_id: uuid.UUID,
    payload: dict,
    db: AsyncSession,
    trigger_run_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """Enqueue a mutation job. Returns the job UUID."""
    row = MemoryMutationQueueModel(
        user_id=user_id,
        payload=payload,
        status="pending",
        trigger_run_id=trigger_run_id,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    logger.info("Enqueued mutation job_id=%s user_id=%s", row.id, user_id)
    return row.id


async def db_reap_stale_mutation_jobs(db: AsyncSession, stale_after_seconds: int = 300) -> int:
    """Reset jobs stuck in 'processing' (e.g., after a process restart) back to 'pending'."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=stale_after_seconds)
    result = await db.execute(
        update(MemoryMutationQueueModel)
        .where(
            MemoryMutationQueueModel.status == "processing",
            MemoryMutationQueueModel.started_at < cutoff,
        )
        .values(status="pending", started_at=None)
    )
    await db.commit()
    reaped = result.rowcount or 0
    if reaped:
        logger.warning("Reaped %d stale mutation job(s) back to pending", reaped)
    return reaped


async def db_claim_next_mutation_job(db: AsyncSession) -> MemoryMutationQueueModel | None:
    """Claim the oldest ready pending job using FOR UPDATE SKIP LOCKED."""
    try:
        now = datetime.now(timezone.utc)
        result = await db.execute(
            select(MemoryMutationQueueModel)
            .where(
                MemoryMutationQueueModel.status == "pending",
                or_(
                    MemoryMutationQueueModel.next_retry_at.is_(None),
                    MemoryMutationQueueModel.next_retry_at <= now,
                ),
            )
            .order_by(MemoryMutationQueueModel.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        row = result.scalar_one_or_none()
        if not row:
            return None
        row.status = "processing"
        row.started_at = now
        await db.commit()
        await db.refresh(row)
        return row
    except Exception as e:
        await db.rollback()
        raise Exception(f"Error claiming mutation job: {e}") from e


async def db_mark_mutation_done(
    job_id: uuid.UUID,
    db: AsyncSession,
    before_memory_ids: list[uuid.UUID] | None = None,
    after_memory_ids: list[uuid.UUID] | None = None,
) -> None:
    await db.execute(
        update(MemoryMutationQueueModel)
        .where(MemoryMutationQueueModel.id == job_id)
        .values(
            status="done",
            before_memory_ids=before_memory_ids or [],
            after_memory_ids=after_memory_ids or [],
            finished_at=func.now(),
            error_message=None,
        )
    )
    await db.commit()


async def db_mark_mutation_failed(
    job_id: uuid.UUID,
    error_message: str,
    db: AsyncSession,
    max_retries: int = MAX_MUTATION_RETRIES,
) -> None:
    """Retry with exponential backoff up to max_retries before marking terminally failed."""
    result = await db.execute(
        select(MemoryMutationQueueModel).where(MemoryMutationQueueModel.id == job_id)
    )
    job = result.scalar_one_or_none()
    if job is None:
        return

    next_attempt = (job.retry_count or 0) + 1
    if next_attempt < max_retries:
        backoff_seconds = 15 * (2 ** (next_attempt - 1))
        job.status = "pending"
        job.retry_count = next_attempt
        job.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=backoff_seconds)
        job.error_message = error_message
        job.started_at = None
    else:
        job.status = "failed"
        job.retry_count = next_attempt
        job.error_message = error_message
        job.finished_at = datetime.now(timezone.utc)

    await db.commit()


async def db_mark_mutation_discarded(job_id: uuid.UUID, db: AsyncSession, commit: bool = True) -> None:
    await db.execute(
        update(MemoryMutationQueueModel)
        .where(MemoryMutationQueueModel.id == job_id)
        .values(status="discarded", finished_at=func.now(), error_message=None)
    )
    if commit:
        await db.commit()
    else:
        await db.flush()
