"""
Raw Episodic Transcript Search & Window Retrieval Service.

Complements Coherence's derived memory layer by making raw conversation turns
(`messages.content_tsv`) directly searchable via Neon `lakebase_bm25` or native
PostgreSQL `GIN` full-text search—recovering exact details that distillation may omit.
"""

from __future__ import annotations

import logging
from typing import Any
import uuid

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db_models import ConversationModel, MessageModel

logger = logging.getLogger(__name__)

_use_messages_bm25: bool | None = None


async def detect_message_search_backend(db: AsyncSession, force_refresh: bool = False) -> bool:
    """Return True if Neon's lakebase_bm25 index exists on messages.content_tsv."""
    global _use_messages_bm25
    if _use_messages_bm25 is not None and not force_refresh:
        return _use_messages_bm25
    try:
        res = await db.execute(
            text(
                """
                SELECT 1
                FROM pg_indexes
                WHERE schemaname = 'public'
                  AND tablename = 'messages'
                  AND indexname = 'ix_messages_content_bm25'
                LIMIT 1
                """
            )
        )
        _use_messages_bm25 = bool(res.scalar())
    except Exception as exc:
        logger.warning("Failed to detect ix_messages_content_bm25, using GIN FTS: %s", exc)
        _use_messages_bm25 = False
    return _use_messages_bm25


async def search_conversation_transcripts(
    query: str,
    user_id: uuid.UUID,
    db: AsyncSession,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """
    Full-text / BM25 search over raw episodic conversation messages owned by `user_id`.
    Returns top matching turns with conversation title, timestamps, and relevance score.
    """
    clean_query = (query or "").strip()
    if not clean_query or limit < 1:
        return []

    use_bm25 = await detect_message_search_backend(db)
    if use_bm25:
        sql = text(
            """
            SELECT
                m.id AS message_id,
                m.conversation_id,
                c.title AS conversation_title,
                m.role::text AS role,
                m.content,
                m.created_at,
                -bm25_score AS score
            FROM (
                SELECT
                    id,
                    conversation_id,
                    role,
                    content,
                    created_at,
                    content_tsv <@> to_bm25query(to_tsvector('english', :qtext), 'ix_messages_content_bm25') AS bm25_score
                FROM messages
                WHERE conversation_id IN (SELECT id FROM conversations WHERE user_id = :user_id)
                ORDER BY bm25_score ASC
                LIMIT :prefetch
            ) m
            JOIN conversations c ON c.id = m.conversation_id
            WHERE m.bm25_score < 0
            ORDER BY m.bm25_score ASC, m.created_at DESC, m.id
            LIMIT :limit
            """
        )
        params = {"qtext": clean_query, "user_id": user_id, "prefetch": max(limit * 6, 60), "limit": limit}
    else:
        # Use OR-joined lexemes so multi-word natural
        # questions still match raw turns even when not every word appears in one turn.
        sql = text(
            """
            WITH q AS (
                SELECT
                    CASE
                        WHEN plainto_tsquery('english', :qtext) <> ''::tsquery THEN
                            to_tsquery(
                                'english',
                                replace(plainto_tsquery('english', :qtext)::text, ' & ', ' | ')
                            )
                        ELSE ''::tsquery
                    END AS tsq,
                    plainto_tsquery('english', :qtext) AS exact_tsq
            )
            SELECT
                m.id AS message_id,
                m.conversation_id,
                c.title AS conversation_title,
                m.role::text AS role,
                m.content,
                m.created_at,
                (
                    ts_rank_cd(m.content_tsv, q.tsq)
                    + CASE WHEN q.exact_tsq <> ''::tsquery AND m.content_tsv @@ q.exact_tsq THEN 1.0 ELSE 0.0 END
                ) AS score
            FROM messages m
            JOIN conversations c ON c.id = m.conversation_id
            CROSS JOIN q
            WHERE c.user_id = :user_id
              AND q.tsq <> ''::tsquery
              AND m.content_tsv @@ q.tsq
            ORDER BY score DESC, m.created_at DESC, m.id
            LIMIT :limit
            """
        )
        params = {"qtext": clean_query, "user_id": user_id, "limit": limit}

    rows = (await db.execute(sql, params)).mappings().all()
    results = []
    for row in rows:
        content = str(row["content"])
        snippet = content if len(content) <= 280 else content[:277].rstrip() + "…"
        results.append(
            {
                "message_id": str(row["message_id"]),
                "conversation_id": str(row["conversation_id"]),
                "conversation_title": row["conversation_title"] or "Untitled conversation",
                "role": row["role"],
                "content": content,
                "snippet": snippet,
                "created_at": row["created_at"].isoformat() if row["created_at"] else None,
                "score": round(float(row["score"] or 0.0), 4),
            }
        )
    return results


async def fetch_conversation_window(
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
    *,
    around_message_id: uuid.UUID | None = None,
    window: int = 8,
) -> dict[str, Any]:
    """
    Fetch raw episodic messages for a user-owned conversation, optionally centered
    around a specific matched `around_message_id` (+/- `window` messages).
    """
    conv = (
        await db.execute(
            select(ConversationModel).where(
                ConversationModel.id == conversation_id,
                ConversationModel.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    if conv is None:
        raise ValueError(f"Conversation {conversation_id} not found")

    all_msgs = list(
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

    selected = all_msgs
    if around_message_id is not None:
        match_idx = next((i for i, m in enumerate(all_msgs) if m.id == around_message_id), None)
        if match_idx is None:
            raise ValueError(f"Message {around_message_id} not found in conversation {conversation_id}")
        lo = max(0, match_idx - window)
        hi = min(len(all_msgs), match_idx + window + 1)
        selected = all_msgs[lo:hi]
    elif window > 0 and len(all_msgs) > window * 2:
        selected = all_msgs[-(window * 2) :]

    return {
        "conversation_id": str(conv.id),
        "title": conv.title or "Untitled conversation",
        "created_at": conv.created_at.isoformat() if conv.created_at else None,
        "total_messages": len(all_msgs),
        "returned_messages": len(selected),
        "messages": [
            {
                "id": str(m.id),
                "role": m.role.value if hasattr(m.role, "value") else str(m.role),
                "content": m.content,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in selected
        ],
    }
