"""
Coherence Remote MCP Server (Model Context Protocol — Streamable HTTP / JSON-RPC 2.0).

Allows external personal agents & IDEs (Claude, Cursor, Grok Bot, ChatGPT custom MCP,
Perplexity Computer) to share Coherence's single-store Postgres pgvector + graph memory
using scoped `coh_` Bearer API keys.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any, Awaitable, Callable
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db_models import ApiKeyModel, MemoryKind, MemoryModel, UserModel
from app.harness.tools import translate_query_filters
from app.harness.types import StructuredQueryFilters
from app.models import MemoryCreate, MemoryUpdate
from app.services.db_service import (
    db_get_core_profile_memories,
    db_get_memory_by_id,
    db_get_memory_history,
)
from app.services.embedding_service import embed_text
from app.services.graph_service import get_user_memory_graph
from app.services.memory_file_service import get_memory_file, list_memory_files
from app.services.memory_service import (
    create_memory,
    db_memory_to_memory,
    get_memory_by_query,
    update_memory,
)
from app.services.transcript_service import fetch_conversation_window, search_conversation_transcripts
from app.utils.ids import parse_uuid

MCP_PROTOCOL_VERSION = "2025-03-26"
MCP_SERVER_INFO = {
    "name": "coherence-memory",
    "version": "2.0.0",
}

EmbedFn = Callable[[str], Awaitable[list[float]]]

TOOL_SCOPES: dict[str, str] = {
    "recall_memories": "memory:read",
    "remember_fact": "memory:write",
    "update_memory": "memory:write",
    "get_memory_history": "memory:read",
    "list_recent_memories": "memory:read",
    "get_memory_graph": "memory:read",
    "read_memory_file": "memory:read",
    "search_conversations": "memory:read",
    "fetch_conversation": "memory:read",
}

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "recall_memories",
        "description": (
            "Search the user's long-term personal memories using hybrid dense (pgvector) + "
            "BM25/FTS RRF search, cross-encoder reranking, recency/importance scoring, and "
            "optional 2-hop knowledge-graph expansion."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What personal facts, preferences, or events to recall."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 8},
                "memory_category": {"type": ["string", "null"], "enum": ["fact", "preference", "event", None]},
                "time_range": {"type": ["string", "null"], "enum": ["today", "last_week", "last_month", "last_year", "all", None]},
                "tags": {"type": "array", "items": {"type": "string"}},
                "include_graph": {"type": "boolean", "default": True},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "remember_fact",
        "description": (
            "Store a new durable personal fact, preference, procedural instruction, or event "
            "in Coherence's long-term memory store (with automatic exact & cosine deduplication)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "content": {"type": "string", "description": "Concise third-person memory text."},
                "memory_category": {"type": ["string", "null"], "enum": ["fact", "preference", "event", None]},
                "kind": {"type": ["string", "null"], "enum": ["semantic", "episodic", "procedural", "core", None]},
                "tags": {"type": "array", "items": {"type": "string"}},
                "importance_score": {"type": "number", "minimum": 1.0, "maximum": 10.0, "default": 6.0},
            },
            "required": ["content"],
            "additionalProperties": False,
        },
    },
    {
        "name": "update_memory",
        "description": (
            "Version-update an existing memory atomically: creates a new replacement memory "
            "and supersedes the old one while preserving full version history."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "memory_id": {"type": "string", "description": "UUID of the existing memory to supersede."},
                "new_content": {"type": "string", "description": "Updated memory text."},
                "tags": {"type": "array", "items": {"type": "string"}},
                "importance_score": {"type": "number", "minimum": 1.0, "maximum": 10.0},
            },
            "required": ["memory_id", "new_content"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_memory_history",
        "description": "Retrieve the complete chronological version lineage (superseded and active versions) for a memory UUID.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "memory_id": {"type": "string", "description": "UUID of any memory in the version chain."},
            },
            "required": ["memory_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_recent_memories",
        "description": "List the user's most recent active memories, optionally filtered by category or cognitive kind.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 15},
                "memory_category": {"type": ["string", "null"], "enum": ["fact", "preference", "event", None]},
                "kind": {"type": ["string", "null"], "enum": ["semantic", "episodic", "procedural", "core", None]},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_memory_graph",
        "description": "Inspect the user's temporal knowledge graph (entities, relations, and stats).",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "search_conversations",
        "description": "Search past conversation messages for exact details. Returns ranked messages and their conversation IDs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "fetch_conversation",
        "description": "Read messages around a search hit, or read recent messages in a conversation. Set window to 0 without an anchor for the full transcript.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {"type": "string", "format": "uuid"},
                "around_message_id": {"type": "string", "format": "uuid"},
                "window": {"type": "integer", "minimum": 0, "maximum": 50, "default": 8},
            },
            "required": ["conversation_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_memory_file",
        "description": (
            "Read a compiled Markdown memory file ('MEMORY.md', 'USER.md', 'STYLE.md', 'RECENT.md', "
            "or 'topics/<slug>.md') or pass path='*' to list all available files."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Virtual file path (e.g. 'MEMORY.md', 'topics/career.md', or '*' to list files).",
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
]

MCP_RESOURCES: list[dict[str, Any]] = [
    {
        "uri": "memory://profile",
        "name": "Core User Profile & Preferences",
        "description": "Pinned core identity facts and procedural interaction preferences.",
        "mimeType": "text/markdown",
    },
    {
        "uri": "memory://recent",
        "name": "Recent Active Memories",
        "description": "The 20 most recently created active memories in JSON format.",
        "mimeType": "application/json",
    },
    {
        "uri": "memory://files/MEMORY.md",
        "name": "MEMORY.md (Working Memory Index)",
        "description": "Token-budgeted working memory index covering core identity, style, topic files, and recent highlights.",
        "mimeType": "text/markdown",
    },
    {
        "uri": "memory://files/USER.md",
        "name": "USER.md (Core Identity)",
        "description": "Compiled Markdown of active core identity memories.",
        "mimeType": "text/markdown",
    },
    {
        "uri": "memory://files/STYLE.md",
        "name": "STYLE.md (Procedural Preferences)",
        "description": "Compiled Markdown of active procedural communication and workflow preferences.",
        "mimeType": "text/markdown",
    },
]


def _jsonrpc_ok(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _has_scope(api_key: ApiKeyModel, scope: str) -> bool:
    return scope in (api_key.scopes or [])


def _tool_result(text: str, structured: Any = None, is_error: bool = False) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }
    if structured is not None:
        payload["structuredContent"] = structured
    return payload


async def _dispatch_tool(
    name: str,
    args: dict[str, Any],
    *,
    user: UserModel,
    api_key: ApiKeyModel,
    db: AsyncSession,
    embed_fn: EmbedFn,
) -> tuple[dict[str, Any] | None, tuple[int, str] | None]:
    required_scope = TOOL_SCOPES.get(name)
    if required_scope is None:
        return None, (-32602, f"Unknown tool: {name}")
    if not _has_scope(api_key, required_scope):
        return None, (-32003, f"API key missing required scope '{required_scope}' for tool '{name}'")

    if name == "recall_memories":
        query = str(args.get("query") or "").strip()
        if not query:
            return None, (-32602, "Parameter 'query' is required")
        limit = max(1, min(25, int(args.get("limit", 8))))
        include_graph = bool(args.get("include_graph", True))
        filters = translate_query_filters(
            StructuredQueryFilters(
                time_range=args.get("time_range"),
                memory_category=args.get("memory_category"),
                tags=args.get("tags") or [],
            )
        )
        dense = await embed_fn(query)
        results = await get_memory_by_query(
            query=query,
            dense_query_vector=dense,
            user_id=user.id,
            db=db,
            limit=max(limit, 15),
            top_n=limit,
            filters=filters,
            include_graph_expansion=include_graph,
        )
        serialized = [
            {
                "id": str(item["memory"].id),
                "content": item["memory"].content,
                "memory_type": item["memory"].memory_type,
                "kind": item["memory"].kind,
                "memory_category": item["memory"].memory_category,
                "tags": item["memory"].tags,
                "similarity": round(float(item.get("similarity", 0.0)), 4),
                "composite_score": round(float(item.get("composite_score", item.get("similarity", 0.0))), 4),
                "via_graph": bool(item.get("via_graph", False)),
                "created_at": item["memory"].created_at.isoformat(),
            }
            for item in results[:limit]
        ]
        if not serialized:
            return _tool_result("No matching memories found.", {"memories": []}), None
        lines = [
            f"- [{m['id']}] ({m['kind']}/{m['memory_category'] or 'general'}, score={m['composite_score']:.2f}"
            f"{', graph' if m['via_graph'] else ''}): {m['content']}"
            for m in serialized
        ]
        return _tool_result("\n".join(lines), {"memories": serialized}), None

    if name == "search_conversations":
        query = str(args.get("query") or "").strip()
        if not query:
            return None, (-32602, "Parameter 'query' is required")
        try:
            limit = max(1, min(50, int(args.get("limit", 10))))
        except (TypeError, ValueError):
            return None, (-32602, "Parameter 'limit' must be an integer")
        matches = await search_conversation_transcripts(query, user.id, db, limit=limit)
        result = {"matches": matches}
        return _tool_result(json.dumps(result), result), None

    if name == "fetch_conversation":
        try:
            conversation_id = parse_uuid(args.get("conversation_id", ""))
            anchor = args.get("around_message_id")
            anchor_id = parse_uuid(anchor) if anchor is not None else None
            window = max(0, min(50, int(args.get("window", 8))))
        except (TypeError, ValueError):
            return None, (-32602, "Conversation and message IDs must be UUIDs and 'window' must be an integer")
        try:
            result = await fetch_conversation_window(
                conversation_id, user.id, db, around_message_id=anchor_id, window=window
            )
        except ValueError as exc:
            return _tool_result(str(exc), is_error=True), None
        return _tool_result(json.dumps(result), result), None

    if name == "remember_fact":
        content = str(args.get("content") or "").strip()
        if not content:
            return None, (-32602, "Parameter 'content' is required")
        dense = await embed_fn(content)
        mem_create = MemoryCreate(
            content=content,
            memory_type="explicit",
            memory_category=args.get("memory_category"),
            kind=args.get("kind"),
            source="mcp",
            tags=list(args.get("tags") or []),
            importance_score=float(args.get("importance_score", 6.0)),
        )
        res = await create_memory(mem_create, dense, user.id, db)
        mem_dict = res["memory"].model_dump(mode="json")
        if res["is_duplicate"]:
            msg = f"Duplicate memory ({res['duplicate_type']} match); existing memory id={mem_dict['id']}."
        else:
            msg = f"Stored memory id={mem_dict['id']}: {mem_dict['content']}"
        return _tool_result(
            msg,
            {"memory": mem_dict, "is_duplicate": res["is_duplicate"], "duplicate_type": res["duplicate_type"]},
        ), None

    if name == "update_memory":
        raw_id = str(args.get("memory_id") or "").strip()
        new_content = str(args.get("new_content") or "").strip()
        if not raw_id or not new_content:
            return None, (-32602, "Parameters 'memory_id' and 'new_content' are required")
        try:
            old_uuid = parse_uuid(raw_id)
            old_mem = await db_get_memory_by_id(old_uuid, user.id, db)
        except ValueError as exc:
            return _tool_result(str(exc), is_error=True), None

        now = datetime.now(timezone.utc)
        dense = await embed_fn(new_content)
        try:
            replacement = await create_memory(
                MemoryCreate(
                    content=new_content,
                    memory_type="explicit",
                    memory_category=old_mem.memory_category,
                    kind=old_mem.kind.value if hasattr(old_mem.kind, "value") else str(old_mem.kind),
                    source="mcp",
                    tags=list(args["tags"]) if "tags" in args and args["tags"] is not None else list(old_mem.tags or []),
                    importance_score=float(args.get("importance_score", old_mem.importance_score)),
                    valid_from=now,
                ),
                dense,
                user.id,
                db,
                bypass_similarity_check=True,
                commit=False,
            )
            new_mem = replacement["memory"]
            await update_memory(
                old_uuid,
                MemoryUpdate(
                    superseded_by_id=new_mem.id,
                    superseded_at=now,
                    valid_to=old_mem.valid_to or now,
                ),
                None,
                user.id,
                db,
                commit=False,
            )
            await db.commit()
        except Exception:
            await db.rollback()
            raise

        return _tool_result(
            f"Updated memory {old_uuid} -> new version {new_mem.id}: {new_mem.content}",
            {"previous_memory_id": str(old_uuid), "memory": new_mem.model_dump(mode="json")},
        ), None

    if name == "get_memory_history":
        raw_id = str(args.get("memory_id") or "").strip()
        try:
            mem_uuid = parse_uuid(raw_id)
            versions = await db_get_memory_history(mem_uuid, user.id, db)
        except ValueError as exc:
            return _tool_result(str(exc), is_error=True), None

        serialized = [db_memory_to_memory(v).model_dump(mode="json") for v in versions]
        lines = [
            f"- [{v['id']}] ({'active' if not v['superseded_by_id'] else 'superseded'}) "
            f"valid_from={v['valid_from']}: {v['content']}"
            for v in serialized
        ]
        return _tool_result("\n".join(lines), {"versions": serialized}), None

    if name == "list_recent_memories":
        limit = max(1, min(50, int(args.get("limit", 15))))
        stmt = select(MemoryModel).where(
            MemoryModel.user_id == user.id,
            MemoryModel.superseded_by_id.is_(None),
            MemoryModel.archived_at.is_(None),
        )
        if args.get("memory_category"):
            stmt = stmt.where(MemoryModel.memory_category == args["memory_category"])
        if args.get("kind"):
            stmt = stmt.where(MemoryModel.kind == MemoryKind(args["kind"]))
        stmt = stmt.order_by(MemoryModel.created_at.desc()).limit(limit)
        rows = list((await db.execute(stmt)).scalars().all())
        serialized = [db_memory_to_memory(r).model_dump(mode="json") for r in rows]
        if not serialized:
            return _tool_result("No active memories found.", {"memories": []}), None
        lines = [f"- [{m['id']}] ({m['kind']}/{m['memory_category'] or 'general'}): {m['content']}" for m in serialized]
        return _tool_result("\n".join(lines), {"memories": serialized}), None

    if name == "get_memory_graph":
        graph = await get_user_memory_graph(user.id, db)
        stats = graph["stats"]
        summary = (
            f"Memory graph: {stats['active_memories']} active memories ({stats['memories']} total), "
            f"{stats['entities']} entities, {stats['edges']} edges."
        )
        return _tool_result(summary, graph), None

    if name == "read_memory_file":
        raw_path = str(args.get("path") or "").strip()
        if not raw_path:
            return None, (-32602, "Parameter 'path' is required")
        if raw_path == "*":
            files = await list_memory_files(user.id, db)
            lines = [f"- `{f['path']}` ({f['memory_count']} memories, {f['token_count']} tokens)" for f in files]
            return _tool_result("\n".join(lines), {"files": files}), None
        try:
            doc = await get_memory_file(user.id, raw_path, db)
        except ValueError as exc:
            return _tool_result(str(exc), is_error=True), None
        return _tool_result(doc["content"], doc), None

    return None, (-32602, f"Unknown tool: {name}")


async def _read_resource(
    uri: str,
    *,
    user: UserModel,
    api_key: ApiKeyModel,
    db: AsyncSession,
) -> tuple[dict[str, Any] | None, tuple[int, str] | None]:
    if not _has_scope(api_key, "memory:read"):
        return None, (-32003, "API key missing required scope 'memory:read'")

    if uri == "memory://profile":
        rows = await db_get_core_profile_memories(user.id, db, limit=16)
        if not rows:
            md = "# Core User Profile\n\nNo core or procedural memories stored yet."
        else:
            core_lines = [f"- {r.content}" for r in rows if r.kind == MemoryKind.CORE]
            proc_lines = [f"- {r.content}" for r in rows if r.kind == MemoryKind.PROCEDURAL]
            sections = ["# Core User Profile"]
            if core_lines:
                sections.append("## Core Identity & Facts\n" + "\n".join(core_lines))
            if proc_lines:
                sections.append("## Procedural Preferences\n" + "\n".join(proc_lines))
            md = "\n\n".join(sections)
        return {
            "contents": [
                {"uri": uri, "mimeType": "text/markdown", "text": md}
            ]
        }, None

    if uri == "memory://recent":
        rows = list(
            (
                await db.execute(
                    select(MemoryModel)
                    .where(
                        MemoryModel.user_id == user.id,
                        MemoryModel.superseded_by_id.is_(None),
                        MemoryModel.archived_at.is_(None),
                    )
                    .order_by(MemoryModel.created_at.desc())
                    .limit(20)
                )
            )
            .scalars()
            .all()
        )
        serialized = [db_memory_to_memory(r).model_dump(mode="json") for r in rows]
        return {
            "contents": [
                {"uri": uri, "mimeType": "application/json", "text": json.dumps(serialized, indent=2)}
            ]
        }, None

    if uri.startswith("memory://files/"):
        file_path = uri[len("memory://files/") :]
        try:
            doc = await get_memory_file(user.id, file_path, db)
        except ValueError as exc:
            return None, (-32602, str(exc))
        return {
            "contents": [
                {"uri": uri, "mimeType": "text/markdown", "text": doc["content"]}
            ]
        }, None

    return None, (-32602, f"Unknown resource URI: {uri}")


async def handle_mcp_jsonrpc(
    body: dict[str, Any],
    *,
    user: UserModel,
    api_key: ApiKeyModel,
    db: AsyncSession,
    embed_fn: EmbedFn | None = None,
) -> dict[str, Any] | None:
    """
    Process a single JSON-RPC 2.0 MCP message.
    Returns None for JSON-RPC notifications (no 'id' field).
    """
    if not isinstance(body, dict) or body.get("jsonrpc") != "2.0" or not isinstance(body.get("method"), str):
        return _jsonrpc_error(body.get("id") if isinstance(body, dict) else None, -32600, "Invalid JSON-RPC 2.0 request")

    method: str = body["method"]
    req_id = body.get("id")
    params: dict[str, Any] = body.get("params") or {}
    is_notification = "id" not in body

    if method == "notifications/initialized" or (method.startswith("notifications/") and is_notification):
        return None

    if method == "initialize":
        return _jsonrpc_ok(
            req_id,
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "serverInfo": MCP_SERVER_INFO,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                },
            },
        )

    if method == "ping":
        return _jsonrpc_ok(req_id, {})

    if method == "tools/list":
        return _jsonrpc_ok(req_id, {"tools": MCP_TOOLS})

    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            return _jsonrpc_error(req_id, -32602, "'arguments' must be a JSON object")
        result, err = await _dispatch_tool(
            tool_name,
            arguments,
            user=user,
            api_key=api_key,
            db=db,
            embed_fn=embed_fn or embed_text,
        )
        if err is not None:
            return _jsonrpc_error(req_id, err[0], err[1])
        return _jsonrpc_ok(req_id, result or {})

    if method == "resources/list":
        return _jsonrpc_ok(req_id, {"resources": MCP_RESOURCES})

    if method == "resources/read":
        uri = str(params.get("uri") or "")
        result, err = await _read_resource(uri, user=user, api_key=api_key, db=db)
        if err is not None:
            return _jsonrpc_error(req_id, err[0], err[1])
        return _jsonrpc_ok(req_id, result or {})

    return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")
