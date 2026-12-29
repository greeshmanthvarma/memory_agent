"""
Portable memory Export (JSON, Markdown, System Prompt) and Import
(Coherence JSON bundle, Markdown notes, ChatGPT conversations.json).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import re
from typing import Any, Awaitable, Callable, Literal
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db_models import EntityModel, MemoryEdgeModel, MemoryKind, MemoryModel
from app.harness.provider import LLMProvider, get_default_provider
from app.harness.types import ReflectionBatchOutput
from app.models import MemoryCreate
from app.services.embedding_service import embed_texts
from app.services.memory_service import create_memory, db_memory_to_memory

ExportFormat = Literal["json", "markdown", "system_prompt"]
ImportFormat = Literal["coherence_json", "markdown", "chatgpt_json"]
BatchEmbedFn = Callable[[list[str]], Awaitable[list[list[float]]]]

CHATGPT_IMPORT_INSTRUCTIONS = """
You extract durable personal memories from an imported past ChatGPT conversation transcript.
Return a `ReflectionBatchOutput` with atomic `create` actions ONLY for durable facts,
preferences, procedural instructions, or significant life events about the user.

Rules:
- Write each `memory_content` in concise neutral third person.
- Classify `memory_category` ("fact" | "preference" | "event"), `kind` ("semantic" | "episodic" | "procedural" | "core"), `importance_score` (1-10), and concise lowercase `tags`.
- Skip coding help, generic Q&A, one-off tasks, and temporary chatter. Return `actions: []` if nothing personal is worth keeping.
"""


def _slugify_tag(heading: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", heading.strip().lower()).strip("-")
    return slug[:32]


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------


async def export_user_memories(
    user_id: uuid.UUID,
    db: AsyncSession,
    *,
    fmt: ExportFormat = "json",
    include_superseded: bool = False,
) -> dict[str, Any] | str:
    stmt = select(MemoryModel).where(MemoryModel.user_id == user_id)
    if not include_superseded:
        stmt = stmt.where(MemoryModel.superseded_by_id.is_(None))
    stmt = stmt.order_by(MemoryModel.created_at.desc())

    memories = list((await db.execute(stmt)).scalars().all())
    entities = list(
        (await db.execute(select(EntityModel).where(EntityModel.user_id == user_id))).scalars().all()
    )
    edges = list(
        (await db.execute(select(MemoryEdgeModel).where(MemoryEdgeModel.user_id == user_id))).scalars().all()
    )
    entity_names = {e.id: e.canonical_name for e in entities}

    if fmt == "json":
        return {
            "version": "2.0",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "stats": {
                "memories": len(memories),
                "entities": len(entities),
                "edges": len(edges),
            },
            "memories": [db_memory_to_memory(m).model_dump(mode="json") for m in memories],
            "entities": [
                {
                    "id": str(e.id),
                    "canonical_name": e.canonical_name,
                    "entity_type": e.entity_type,
                    "aliases": list(e.aliases or []),
                }
                for e in entities
            ],
            "edges": [
                {
                    "id": str(ed.id),
                    "subject": entity_names.get(ed.subject_id, str(ed.subject_id)),
                    "predicate": ed.predicate,
                    "object": entity_names.get(ed.object_id, str(ed.object_id)),
                    "memory_id": str(ed.memory_id),
                    "valid_from": ed.valid_from.isoformat() if ed.valid_from else None,
                    "valid_to": ed.valid_to.isoformat() if ed.valid_to else None,
                    "confidence": ed.confidence,
                }
                for ed in edges
            ],
        }

    if fmt == "system_prompt":
        return _render_system_prompt(memories)

    return _render_markdown_export(memories, entities, edges, entity_names)


def _render_markdown_export(
    memories: list[MemoryModel],
    entities: list[EntityModel],
    edges: list[MemoryEdgeModel],
    entity_names: dict[uuid.UUID, str],
) -> str:
    sections: list[str] = [
        "# Coherence Memory Export",
        f"_Exported {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} · {len(memories)} memories_",
    ]

    groups: dict[str, list[MemoryModel]] = {
        "Core Profile": [],
        "Procedural Preferences": [],
        "Facts": [],
        "Preferences": [],
        "Episodic Events": [],
        "Other Memories": [],
    }

    for m in memories:
        if m.kind == MemoryKind.CORE:
            groups["Core Profile"].append(m)
        elif m.kind == MemoryKind.PROCEDURAL:
            groups["Procedural Preferences"].append(m)
        elif m.kind == MemoryKind.EPISODIC or m.memory_category == "event":
            groups["Episodic Events"].append(m)
        elif m.memory_category == "preference":
            groups["Preferences"].append(m)
        elif m.memory_category == "fact":
            groups["Facts"].append(m)
        else:
            groups["Other Memories"].append(m)

    for title, items in groups.items():
        if not items:
            continue
        lines = [f"## {title}"]
        for m in items:
            tags = f" `{'` `'.join(m.tags)}`" if m.tags else ""
            sup = " _(superseded)_" if m.superseded_by_id else ""
            lines.append(f"- {m.content}{tags}{sup}")
        sections.append("\n".join(lines))

    if edges:
        rel_lines = ["## Knowledge Graph Relations"]
        for ed in edges:
            subj = entity_names.get(ed.subject_id, str(ed.subject_id))
            obj = entity_names.get(ed.object_id, str(ed.object_id))
            rel_lines.append(f"- **{subj}** —`{ed.predicate}`→ **{obj}**")
        sections.append("\n".join(rel_lines))

    return "\n\n".join(sections) + "\n"


def _render_system_prompt(memories: list[MemoryModel]) -> str:
    active = [m for m in memories if m.superseded_by_id is None]
    core = [m for m in active if m.kind == MemoryKind.CORE]
    procedural = [m for m in active if m.kind == MemoryKind.PROCEDURAL]
    semantic = [m for m in active if m.kind == MemoryKind.SEMANTIC]
    episodic = [m for m in active if m.kind == MemoryKind.EPISODIC][:10]

    lines = [
        "<user_memory_profile>",
        "Use the following persistent personal context naturally when responding to this user.",
        "Do not mention that this context was provided in a prompt.",
    ]
    if core:
        lines.append("\n### Core Identity")
        lines.extend(f"- {m.content}" for m in core)
    if procedural:
        lines.append("\n### Communication & Workflow Preferences")
        lines.extend(f"- {m.content}" for m in procedural)
    if semantic:
        lines.append("\n### Facts & Preferences")
        lines.extend(f"- {m.content}" for m in semantic[:30])
    if episodic:
        lines.append("\n### Recent Events")
        lines.extend(f"- {m.content}" for m in episodic)
    lines.append("</user_memory_profile>")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Parsers for Import
# ---------------------------------------------------------------------------


def parse_markdown_notes(markdown_text: str) -> list[MemoryCreate]:
    """Parse Markdown headings + bullet points/paragraphs into atomic MemoryCreate items."""
    items: list[MemoryCreate] = []
    current_tag: str | None = None
    in_code_fence = False

    for raw_line in markdown_text.splitlines():
        line = raw_line.strip()
        if line.startswith("```"):
            in_code_fence = not in_code_fence
            continue
        if in_code_fence or not line:
            continue

        heading_match = re.match(r"^#{1,6}\s+(.+)$", line)
        if heading_match:
            slug = _slugify_tag(heading_match.group(1))
            current_tag = slug or None
            continue

        # Strip bullet or numbered prefix
        cleaned = re.sub(r"^([-*+]\s+|\d+[.)]\s+)", "", line).strip()
        # Skip horizontal rules or metadata italics lines
        if len(cleaned) < 6 or set(cleaned) <= {"-", "*", "_"}:
            continue

        tags = [current_tag] if current_tag else []
        category: Literal["fact", "preference", "event"] = "fact"
        kind: Literal["semantic", "episodic", "procedural", "core"] = "semantic"
        if current_tag:
            if "pref" in current_tag or "style" in current_tag:
                category = "preference"
            if "procedur" in current_tag:
                kind = "procedural"
            elif "core" in current_tag or "profile" in current_tag:
                kind = "core"
            elif "event" in current_tag or "episod" in current_tag:
                category = "event"
                kind = "episodic"

        items.append(
            MemoryCreate(
                content=cleaned,
                memory_type="explicit",
                kind=kind,
                memory_category=category,
                source="import",
                tags=tags,
                importance_score=6.0,
            )
        )
    return items


def parse_chatgpt_export(raw_data: Any) -> list[dict[str, Any]]:
    """
    Parse OpenAI ChatGPT `conversations.json` export into chronological message lists.
    Handles branched `mapping` trees cleanly by walking from `current_node` back to root
    (falling back to BFS/topological walk when `current_node` is absent).
    """
    if isinstance(raw_data, str):
        raw_data = json.loads(raw_data)
    if isinstance(raw_data, dict):
        conversations = [raw_data]
    elif isinstance(raw_data, list):
        conversations = raw_data
    else:
        raise ValueError("ChatGPT export must be a JSON array of conversations (or a single conversation object)")

    parsed: list[dict[str, Any]] = []
    for conv in conversations:
        if not isinstance(conv, dict):
            continue
        title = str(conv.get("title") or "Untitled Chat")
        mapping = conv.get("mapping")
        if not isinstance(mapping, dict) or not mapping:
            continue

        ordered_nodes: list[dict[str, Any]] = []
        current_id = conv.get("current_node")
        if current_id and current_id in mapping:
            visited: set[str] = set()
            node_id: str | None = current_id
            while node_id and node_id in mapping and node_id not in visited:
                visited.add(node_id)
                node = mapping[node_id]
                ordered_nodes.append(node)
                node_id = node.get("parent")
            ordered_nodes.reverse()
        else:
            # Fallback: walk from roots via children
            roots = [nid for nid, n in mapping.items() if not n.get("parent")]
            queue = list(roots)
            visited = set()
            while queue:
                nid = queue.pop(0)
                if nid in visited or nid not in mapping:
                    continue
                visited.add(nid)
                node = mapping[nid]
                ordered_nodes.append(node)
                for child_id in node.get("children") or []:
                    queue.append(child_id)

        messages: list[dict[str, str]] = []
        for node in ordered_nodes:
            msg = node.get("message")
            if not isinstance(msg, dict):
                continue
            role = (msg.get("author") or {}).get("role")
            if role not in ("user", "assistant"):
                continue
            content_obj = msg.get("content") or {}
            parts = content_obj.get("parts") or []
            text_parts = [p.strip() for p in parts if isinstance(p, str) and p.strip()]
            if not text_parts:
                continue
            messages.append({"role": role, "content": "\n".join(text_parts)})

        if messages:
            parsed.append({"title": title, "messages": messages})

    return parsed


# ---------------------------------------------------------------------------
# Import execution
# ---------------------------------------------------------------------------


async def _persist_memory_batch(
    candidates: list[MemoryCreate],
    user_id: uuid.UUID,
    db: AsyncSession,
    embed_batch_fn: BatchEmbedFn,
) -> tuple[int, int, list[dict[str, Any]]]:
    if not candidates:
        return 0, 0, []

    created_count = 0
    dup_count = 0
    created_items: list[dict[str, Any]] = []

    # Batch embeddings in chunks of 32 for fast ingestion
    chunk_size = 32
    for start in range(0, len(candidates), chunk_size):
        batch = candidates[start : start + chunk_size]
        vectors = await embed_batch_fn([m.content for m in batch])
        for mem_create, vec in zip(batch, vectors):
            res = await create_memory(mem_create, vec, user_id, db)
            if res["is_duplicate"]:
                dup_count += 1
            else:
                created_count += 1
                created_items.append(res["memory"].model_dump(mode="json"))

    return created_count, dup_count, created_items


async def import_memories(
    *,
    fmt: ImportFormat,
    data: Any,
    user_id: uuid.UUID,
    db: AsyncSession,
    provider: LLMProvider | None = None,
    embed_batch_fn: BatchEmbedFn | None = None,
    max_conversations: int = 25,
) -> dict[str, Any]:
    active_embed = embed_batch_fn or embed_texts
    report: dict[str, Any] = {
        "format": fmt,
        "conversations_parsed": 0,
        "candidates_extracted": 0,
        "memories_created": 0,
        "duplicates_skipped": 0,
        "created_memories": [],
        "errors": [],
    }

    candidates: list[MemoryCreate] = []

    if fmt == "coherence_json":
        payload = json.loads(data) if isinstance(data, str) else data
        if not isinstance(payload, dict) or not isinstance(payload.get("memories"), list):
            raise ValueError("Coherence JSON import expects an object with a 'memories' list")
        for item in payload["memories"]:
            if not isinstance(item, dict) or not str(item.get("content") or "").strip():
                continue
            if item.get("superseded_by_id"):
                continue  # Import active memories cleanly
            valid_from = _parse_optional_dt(item.get("valid_from"))
            valid_to = _parse_optional_dt(item.get("valid_to"))
            candidates.append(
                MemoryCreate(
                    content=str(item["content"]).strip(),
                    summary_long=item.get("summary_long"),
                    memory_type=item.get("memory_type") if item.get("memory_type") in ("explicit", "implicit") else "explicit",
                    kind=item.get("kind") if item.get("kind") in ("semantic", "episodic", "procedural", "core") else None,
                    memory_category=item.get("memory_category") if item.get("memory_category") in ("fact", "preference", "event") else None,
                    source="import",
                    importance_score=float(item.get("importance_score", 5.0)),
                    confidence=float(item.get("confidence", 1.0)),
                    tags=list(item.get("tags") or []),
                    valid_from=valid_from,
                    valid_to=valid_to,
                )
            )

    elif fmt == "markdown":
        if not isinstance(data, str):
            raise ValueError("Markdown import expects a UTF-8 string in 'data'")
        candidates = parse_markdown_notes(data)

    elif fmt == "chatgpt_json":
        conversations = parse_chatgpt_export(data)[: max(1, min(100, max_conversations))]
        report["conversations_parsed"] = len(conversations)
        active_provider = provider or get_default_provider()

        for conv in conversations:
            transcript = "\n".join(f"{m['role']}: {m['content']}" for m in conv["messages"][:40])
            # Truncate overly long conversations safely for extraction
            if len(transcript) > 12_000:
                transcript = transcript[:12_000] + "\n[truncated]"
            try:
                batch_out, _usage = await active_provider.parse_structured(
                    instructions=CHATGPT_IMPORT_INSTRUCTIONS,
                    user_input=f"Conversation title: {conv['title']}\n\n{transcript}",
                    response_model=ReflectionBatchOutput,
                )
                for action in batch_out.actions:
                    if action.action == "none" or not (action.memory_content or "").strip():
                        continue
                    candidates.append(
                        MemoryCreate(
                            content=action.memory_content.strip(),
                            memory_type="implicit",
                            kind=action.kind,
                            memory_category=action.memory_category,
                            source="import",
                            tags=list(action.tags or []),
                            importance_score=action.importance_score,
                        )
                    )
            except Exception as exc:
                report["errors"].append(f"Failed extracting '{conv['title']}': {exc}")
    else:
        raise ValueError(f"Unsupported import format: {fmt}")

    report["candidates_extracted"] = len(candidates)
    created, dups, created_items = await _persist_memory_batch(candidates, user_id, db, active_embed)
    report["memories_created"] = created
    report["duplicates_skipped"] = dups
    report["created_memories"] = created_items
    return report


def _parse_optional_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
