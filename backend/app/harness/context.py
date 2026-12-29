"""
Single-source-of-truth conversation context loader & automatic token-budget compaction.

Full message history stays untouched in `messages` for the UI; when active tokens
exceed `max_context_tokens`, older turns are summarized into `conversation_compactions`
so subsequent runs load `[latest_compaction] + recent_messages`.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import tiktoken

from app.db_models import ConversationCompactionModel, MessageModel
from app.harness.provider import LLMProvider
from app.harness.types import UsageStats

_encoding = tiktoken.get_encoding("cl100k_base")


def count_message_tokens(messages: list[dict[str, str]], summary: str | None = None) -> int:
    total = len(_encoding.encode(summary)) if summary else 0
    if messages:
        total += len(_encoding.encode(json.dumps(messages)))
    return total


@dataclass
class LoadedContext:
    messages: list[dict[str, str]]
    compacted_summary: str | None = None
    compaction_performed: bool = False
    messages_compacted: int = 0
    tokens_before: int = 0
    tokens_after: int = 0
    usage: UsageStats | None = None


async def load_and_manage_context(
    *,
    conversation_id: uuid.UUID,
    db: AsyncSession,
    provider: LLMProvider,
    max_context_tokens: int = 12_000,
    keep_recent_messages: int = 8,
) -> LoadedContext:
    """
    Load conversation messages after the latest compaction checkpoint and compact
    automatically if the active token budget is exceeded.
    """
    latest_compaction = (
        await db.execute(
            select(ConversationCompactionModel)
            .where(ConversationCompactionModel.conversation_id == conversation_id)
            .order_by(ConversationCompactionModel.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    all_rows = list(
        (
            await db.execute(
                select(MessageModel)
                .where(MessageModel.conversation_id == conversation_id)
                .order_by(MessageModel.created_at.asc(), MessageModel.id.asc())
            )
        )
        .scalars()
        .all()
    )

    # Slice to messages strictly after latest_compaction.up_to_message_id (if present)
    active_rows = all_rows
    prior_summary: str | None = None
    if latest_compaction is not None:
        prior_summary = latest_compaction.summary
        if latest_compaction.up_to_message_id is not None:
            for idx, row in enumerate(all_rows):
                if row.id == latest_compaction.up_to_message_id:
                    active_rows = all_rows[idx + 1 :]
                    break

    formatted = [
        {
            "role": r.role.value if hasattr(r.role, "value") else str(r.role),
            "content": r.content,
        }
        for r in active_rows
    ]
    tokens_before = count_message_tokens(formatted, prior_summary)

    # Only compact if over budget AND there are older turns beyond keep_recent_messages
    if tokens_before <= max_context_tokens or len(active_rows) <= keep_recent_messages:
        return LoadedContext(
            messages=formatted,
            compacted_summary=prior_summary,
            compaction_performed=False,
            tokens_before=tokens_before,
            tokens_after=tokens_before,
        )

    split_idx = len(active_rows) - keep_recent_messages
    to_compact_rows = active_rows[:split_idx]
    kept_rows = active_rows[split_idx:]

    to_compact_formatted = formatted[:split_idx]
    kept_formatted = formatted[split_idx:]

    new_summary, usage = await provider.summarize_for_compaction(
        to_compact_formatted,
        prior_summary=prior_summary,
    )
    summary_tokens = len(_encoding.encode(new_summary))

    compaction_row = ConversationCompactionModel(
        conversation_id=conversation_id,
        up_to_message_id=to_compact_rows[-1].id,
        summary=new_summary,
        token_count=summary_tokens,
    )
    db.add(compaction_row)
    await db.commit()

    tokens_after = count_message_tokens(kept_formatted, new_summary)
    return LoadedContext(
        messages=kept_formatted,
        compacted_summary=new_summary,
        compaction_performed=True,
        messages_compacted=len(to_compact_rows),
        tokens_before=tokens_before,
        tokens_after=tokens_after,
        usage=usage,
    )
