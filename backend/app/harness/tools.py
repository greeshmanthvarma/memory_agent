"""Query filter translation & typed memory tool registry for Agentic mode."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.harness.prompts import select_context_results
from app.harness.types import StructuredQueryFilters
from app.services.db_service import db_get_memory_history
from app.services.embedding_service import embed_text
from app.services.search_service import SearchFilters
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
        embed_fn: EmbedFn = embed_text,
        retrieve_fn: RetrieveFn | None = None,
    ) -> None:
        self._user_id = user_id
        self._session_factory = session_factory
        self._embed_fn = embed_fn
        if retrieve_fn is None:
            from app.services.memory_service import get_memory_by_query

            retrieve_fn = get_memory_by_query
        self._retrieve_fn = retrieve_fn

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
        ]

    async def execute(self, name: str, arguments: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
        """Execute a tool call and return (formatted_text_for_llm, retrieved_memory_dicts)."""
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
            from app.services.memory_service import db_memory_to_memory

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
