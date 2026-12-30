"""Query filter translation & typed memory tool registry for Agentic mode."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any, Awaitable, Callable, Literal
import uuid

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db_models import MemoryModel, UserModel
from app.harness.prompts import select_context_results
from app.harness.types import StructuredQueryFilters
from app.services.db_service import db_get_memory_history
from app.services.embedding_service import embed_text
from app.services.search_service import SearchFilters
from app.services.transcript_service import fetch_conversation_window, search_conversation_transcripts
from app.utils.ids import parse_uuid


def translate_query_filters(
    filters: StructuredQueryFilters | dict[str, Any] | None,
    now: datetime | None = None,
) -> SearchFilters | None:
    """Convert structured LLM query filters into Postgres SearchFilters."""
    if filters is None:
        return None
    if isinstance(filters, dict):
        if not filters:
            return None
        filters = StructuredQueryFilters.model_validate(filters)

    ref_now = now or datetime.now(timezone.utc)
    valid_after: datetime | None = None
    if filters.time_range == "today":
        valid_after = ref_now - timedelta(days=1)
    elif filters.time_range == "last_week":
        valid_after = ref_now - timedelta(days=7)
    elif filters.time_range == "last_month":
        valid_after = ref_now - timedelta(days=30)
    elif filters.time_range == "last_year":
        valid_after = ref_now - timedelta(days=365)

    has_any = any(
        [
            valid_after is not None,
            filters.memory_category is not None,
            filters.memory_type is not None,
            filters.kind is not None,
            bool(filters.tags),
        ]
    )
    if not has_any:
        return None

    return SearchFilters(
        memory_category=filters.memory_category,
        memory_type=filters.memory_type,
        kind=filters.kind,
        tags=list(filters.tags) if filters.tags else None,
        valid_after=valid_after,
    )


EmbedFn = Callable[[str], Awaitable[list[float]]]
RetrieveFn = Callable[..., Awaitable[list[dict[str, Any]]]]


class SearchConversationsArgs(BaseModel):
    query: str
    limit: int = Field(default=10, ge=1, le=50)


class FetchConversationArgs(BaseModel):
    conversation_id: uuid.UUID
    around_message_id: uuid.UUID | None = None
    window: int = Field(default=8, ge=0, le=50)


class SaveMemoryArgs(BaseModel):
    content: str
    memory_category: Literal["fact", "preference", "event"] | None = None
    kind: Literal["semantic", "episodic", "procedural", "core"] | None = None
    tags: list[str] = Field(default_factory=list)
    importance_score: float = Field(default=6, ge=1, le=10)


class ArchiveMemoryArgs(BaseModel):
    memory_id: uuid.UUID


class UpdateMemoryArgs(ArchiveMemoryArgs):
    new_content: str
    tags: list[str] | None = None
    importance_score: float | None = Field(default=None, ge=1, le=10)


ONLINE_TOOLS = {
    "search_conversations": (SearchConversationsArgs, "Search past conversation turns for exact wording or details."),
    "fetch_conversation": (FetchConversationArgs, "Read messages around a hit or the latest messages in a conversation."),
    "save_memory": (SaveMemoryArgs, "Store an explicit memory from the current user's instructions."),
    "update_memory": (UpdateMemoryArgs, "Replace a memory at the user's request while preserving its version history."),
    "archive_memory": (ArchiveMemoryArgs, "Remove a memory from active recall at the user's request."),
}


class MemoryToolRegistry:
    """
    Exposes Coherence's memory operations as OpenAI Responses function tools
    for the Agentic tool-calling loop.
    """

    def __init__(
        self,
        *,
        user_id: uuid.UUID,
        session_factory: Callable[[], AsyncSession],
        conversation_id: uuid.UUID | None = None,
        embed_fn: EmbedFn = embed_text,
        retrieve_fn: RetrieveFn | None = None,
    ) -> None:
        self._user_id = user_id
        self._conversation_id = conversation_id
        self._session_factory = session_factory
        self._embed_fn = embed_fn
        if retrieve_fn is None:
            from app.services.memory_service import get_memory_by_query

            retrieve_fn = get_memory_by_query
        self._retrieve_fn = retrieve_fn
        self.online_memory_changes: list[str] = []

    def openai_tool_definitions(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "name": "search_memories",
                "description": (
                    "Search the user's long-term personal memories (facts, preferences, events, "
                    "location, work, hobbies) using hybrid semantic + BM25 search."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Search query describing what personal facts/events to recall.",
                        },
                        "memory_category": {
                            "type": ["string", "null"],
                            "enum": ["fact", "preference", "event", None],
                            "description": "Optional category filter.",
                        },
                        "time_range": {
                            "type": ["string", "null"],
                            "enum": ["today", "last_week", "last_month", "last_year", "all", None],
                            "description": "Optional recency window.",
                        },
                        "tags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional tag filter.",
                        },
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
            {
                "type": "function",
                "name": "get_memory_history",
                "description": (
                    "Retrieve the full version history (older superseded versions and newer replacements) "
                    "of a specific memory UUID when the user asks how a fact changed over time."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "memory_id": {
                            "type": "string",
                            "description": "UUID of the memory to inspect.",
                        }
                    },
                    "required": ["memory_id"],
                    "additionalProperties": False,
                },
            },
            {
                "type": "function",
                "name": "read_memory_file",
                "description": (
                    "Read a compiled Markdown memory file listed in MEMORY.md "
                    "(e.g. 'USER.md', 'STYLE.md', 'RECENT.md', or 'topics/<slug>.md') for cohesive topic context."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Virtual file path such as 'topics/food.md' or 'RECENT.md'.",
                        }
                    },
                    "required": ["path"],
                    "additionalProperties": False,
                },
            },
            *[
                {
                    "type": "function",
                    "name": name,
                    "description": description,
                    "parameters": {**schema.model_json_schema(), "additionalProperties": False},
                    "strict": False,
                }
                for name, (schema, description) in ONLINE_TOOLS.items()
            ],
        ]

    async def _save_memory(self, args: SaveMemoryArgs, content: str) -> str:
        from app.models import MemoryCreate
        from app.services.memory_service import create_memory

        dense = await self._embed_fn(content)
        async with self._session_factory() as db, db.begin():
            # Serialize saves for the same owner so identical requests can reuse one row.
            await db.execute(select(UserModel.id).where(UserModel.id == self._user_id).with_for_update(key_share=True))
            existing = await db.scalar(
                select(MemoryModel.id)
                .where(
                    MemoryModel.user_id == self._user_id,
                    MemoryModel.content == content,
                    MemoryModel.memory_type == "explicit",
                    MemoryModel.source == "chat",
                    MemoryModel.memory_category.is_not_distinct_from(args.memory_category),
                    MemoryModel.kind == (args.kind or ("episodic" if args.memory_category == "event" else "semantic")),
                    MemoryModel.tags == args.tags,
                    MemoryModel.importance_score == args.importance_score,
                    MemoryModel.archived_at.is_(None),
                    MemoryModel.superseded_by_id.is_(None),
                    MemoryModel.valid_to.is_(None),
                )
                .limit(1)
            )
            if existing:
                return f"Memory {existing} is already saved: {content}"
            result = await create_memory(
                MemoryCreate(
                    content=content,
                    source="chat",
                    conversation_id=self._conversation_id,
                    memory_category=args.memory_category,
                    kind=args.kind,
                    tags=args.tags,
                    importance_score=args.importance_score,
                ),
                dense, self._user_id, db, bypass_similarity_check=True, commit=False,
            )
            memory_id = result["memory"].id
        return f"Saved memory {memory_id}: {content}"

    async def _change_memory(self, args: ArchiveMemoryArgs | UpdateMemoryArgs) -> str:
        from app.models import MemoryCreate
        from app.services.memory_service import create_memory

        if isinstance(args, UpdateMemoryArgs):
            content = args.new_content.strip()
            if not content:
                raise ValueError("Parameter 'new_content' must not be blank.")
            dense = await self._embed_fn(content)

        async with self._session_factory() as db, db.begin():
            old = await db.scalar(
                select(MemoryModel)
                .where(MemoryModel.id == args.memory_id, MemoryModel.user_id == self._user_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if old is None:
                raise ValueError(f"Memory {args.memory_id} not found.")
            if old.superseded_by_id:
                raise ValueError(f"Memory {old.id} was superseded by {old.superseded_by_id}.")
            if old.archived_at:
                if isinstance(args, UpdateMemoryArgs):
                    raise ValueError(f"Memory {old.id} is archived.")
                return f"Memory {old.id} is already archived: {old.content}"

            now = datetime.now(timezone.utc)
            if isinstance(args, UpdateMemoryArgs):
                replacement = await create_memory(
                    MemoryCreate(
                        content=content,
                        source="chat",
                        memory_category=old.memory_category,
                        kind=old.kind,
                        conversation_id=self._conversation_id or old.conversation_id,
                        tags=args.tags if args.tags is not None else old.tags,
                        importance_score=args.importance_score if args.importance_score is not None else old.importance_score,
                        valid_from=now,
                    ),
                    dense, self._user_id, db, bypass_similarity_check=True, commit=False,
                )
                new_id = replacement["memory"].id
                old.superseded_by_id = new_id
                old.superseded_at = now
                old.valid_to = min(old.valid_to, now) if old.valid_to else now
                message = f"Updated memory {old.id} ({old.content}) to {new_id}: {content}"
            else:
                old.valid_to = old.archived_at = now
                message = f"Archived memory {old.id}: {old.content}"
        return message

    async def _execute_online_tool(self, name: str, arguments: dict[str, Any]) -> str:
        args = ONLINE_TOOLS[name][0].model_validate(arguments)
        if isinstance(args, SearchConversationsArgs):
            async with self._session_factory() as db:
                matches = await search_conversation_transcripts(args.query, self._user_id, db, limit=args.limit)
            return json.dumps({"matches": matches})
        if isinstance(args, FetchConversationArgs):
            async with self._session_factory() as db:
                transcript = await fetch_conversation_window(
                    args.conversation_id, self._user_id, db,
                    around_message_id=args.around_message_id, window=args.window,
                )
            return json.dumps(transcript)

        if isinstance(args, SaveMemoryArgs):
            content = args.content.strip()
            if not content:
                raise ValueError("Parameter 'content' must not be blank.")
            message = await self._save_memory(args, content)
        else:
            message = await self._change_memory(args)
        self.online_memory_changes.append(message)
        return message

    async def execute(self, name: str, arguments: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
        """Execute a tool call and return (formatted_text_for_llm, retrieved_memory_dicts)."""
        if name in ONLINE_TOOLS:
            try:
                return await self._execute_online_tool(name, arguments), []
            except ValueError as exc:
                return f"Tool call failed: {exc}", []

        if name == "search_memories":
            query = str(arguments.get("query") or "").strip()
            if not query:
                return "No query provided.", []
            filters = translate_query_filters(
                StructuredQueryFilters(
                    time_range=arguments.get("time_range"),
                    memory_category=arguments.get("memory_category"),
                    tags=arguments.get("tags") or [],
                )
            )
            dense = await self._embed_fn(query)
            async with self._session_factory() as db:
                results = await self._retrieve_fn(
                    query=query,
                    dense_query_vector=dense,
                    user_id=self._user_id,
                    db=db,
                    filters=filters,
                )
            if not results:
                return "No matching memories found.", []
            lines = []
            for item in select_context_results(results, 8):
                mem = item["memory"]
                sim = float(item.get("graph_score", item["similarity"]))
                tags = ", ".join(mem.tags) if getattr(mem, "tags", None) else "none"
                lines.append(
                    f"- [id={mem.id}] ({mem.memory_type}, {mem.memory_category or mem.kind}, score={sim:.2f}, tags={tags}) {mem.content}"
                )
            return "\n".join(lines), results

        if name == "get_memory_history":
            from app.services.memory_service import db_memory_to_memory

            raw_id = str(arguments.get("memory_id") or "").strip()
            try:
                mem_uuid = parse_uuid(raw_id)
            except ValueError:
                return f"Invalid memory_id UUID: {raw_id}", []
            async with self._session_factory() as db:
                try:
                    versions = await db_get_memory_history(mem_uuid, self._user_id, db)
                except ValueError:
                    return f"Memory {raw_id} not found.", []
            converted = [{"memory": db_memory_to_memory(v), "similarity": 1.0, "rrf_score": 0.0} for v in versions]
            lines = [
                f"- [id={v.id}] valid_from={v.valid_from.isoformat()} valid_to={v.valid_to.isoformat() if v.valid_to else 'present'} "
                f"superseded_by={v.superseded_by_id or 'active'}: {v.content}"
                for v in versions
            ]
            return "Version history (oldest -> newest):\n" + "\n".join(lines), converted

        if name == "read_memory_file":
            raw_path = str(arguments.get("path") or "").strip()
            from app.services.memory_file_service import get_memory_file

            async with self._session_factory() as db:
                try:
                    doc = await get_memory_file(self._user_id, raw_path, db)
                except ValueError as exc:
                    return str(exc), []
            return doc["content"], []

        return f"Unknown tool: {name}", []
