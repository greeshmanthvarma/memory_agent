"""
Two-Tier Compiled Markdown Memory Service.

Treats PostgreSQL (`memories` + `entities` + `memory_edges`) as the single ACID source
of truth while exposing human-readable, token-budgeted virtual Markdown files:
- `MEMORY.md`       (read-only compiled working-memory index, <= 1,000 tokens)
- `USER.md`         (editable: active `kind = 'core'` memories)
- `STYLE.md`        (editable: active `kind = 'procedural'` memories)
- `RECENT.md`       (read-only: chronological `kind = 'episodic'` timeline)
- `topics/<slug>.md`(editable: active `kind = 'semantic'` grouped by primary tag)

Saving an editable file runs an atomic 3-pass diff-sync inside ONE Postgres transaction:
1. Exact normalized matches -> untouched (zero wasted embedding calls)
2. Fuzzy matches (SequenceMatcher >= 0.55) -> versioned update (supersedes old row)
3. Unmatched added -> batch-embedded create; unmatched removed -> soft-archive (`valid_to = now()`)

Protected by an ETag/content-hash optimistic lock (`MemoryFileConflictError` -> HTTP 409).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
import hashlib
import re
from typing import Any, Awaitable, Callable
import uuid

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer
import tiktoken

from app.db_models import (
    EntityModel,
    MemoryEdgeModel,
    MemoryKind,
    MemoryModel,
)
from app.models import MemoryCreate, MemoryUpdate
from app.services.embedding_service import embed_texts
from app.services.memory_service import create_memory, update_memory

BatchEmbedFn = Callable[[list[str]], Awaitable[list[list[float]]]]

_encoding = tiktoken.get_encoding("cl100k_base")
_TOPIC_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
FUZZY_EDIT_THRESHOLD = 0.55
DEFAULT_WORKING_MEMORY_MAX_TOKENS = 1000


class MemoryFileConflictError(Exception):
    """Raised when `expected_hash` does not match the current compiled file hash."""

    def __init__(self, message: str, current_file: dict[str, Any]) -> None:
        super().__init__(message)
        self.current_file = current_file


def count_tokens(text: str) -> int:
    return len(_encoding.encode(text)) if text else 0


def slugify_topic(tag: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (tag or "").strip().lower()).strip("-")
    return slug[:48] or "general"


def primary_topic_slug(tags: list[str] | None) -> str:
    for tag in tags or []:
        if tag and tag.strip():
            return slugify_topic(tag)
    return "general"


def _title_from_slug(slug: str) -> str:
    return " ".join(part.capitalize() for part in re.split(r"[-_]+", slug) if part) or "General"


def normalize_memory_file_path(raw_path: str) -> str:
    """Validate and canonicalize a virtual memory file path."""
    cleaned = (raw_path or "").strip().lstrip("/")
    if not cleaned or "\\" in cleaned or ".." in cleaned.split("/"):
        raise ValueError(f"Invalid memory file path: {raw_path!r}")

    upper_map = {
        "memory.md": "MEMORY.md",
        "user.md": "USER.md",
        "style.md": "STYLE.md",
        "recent.md": "RECENT.md",
    }
    if cleaned.lower() in upper_map:
        return upper_map[cleaned.lower()]

    if cleaned.lower().startswith("topics/") and cleaned.lower().endswith(".md"):
        slug = cleaned[len("topics/") : -len(".md")].strip().lower()
        if not _TOPIC_SLUG_RE.match(slug):
            raise ValueError(
                f"Invalid topic filename {raw_path!r}; use lowercase letters, numbers, hyphens, or underscores."
            )
        return f"topics/{slug}.md"

    raise ValueError(
        f"Unsupported memory file path {raw_path!r}. "
        "Valid paths: MEMORY.md, USER.md, STYLE.md, RECENT.md, or topics/<slug>.md"
    )


def _normalize_line(text: str) -> str:
    return " ".join(text.strip().lower().split())


def compute_bullets_hash(bullets: list[str]) -> str:
    canonical = "\n".join(b.strip() for b in bullets)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def parse_editable_bullets(markdown_text: str) -> list[str]:
    """
    Extract editable bullet items above any read-only `---` / `## Connected Entities` footer.
    Preserves order and deduplicates exact normalized repeats within the same save.
    """
    bullets: list[str] = []
    seen: set[str] = set()
    in_code_fence = False

    for raw_line in (markdown_text or "").splitlines():
        line = raw_line.strip()
        if line.startswith("```"):
            in_code_fence = not in_code_fence
            continue
        if in_code_fence:
            continue
        if line == "---" or line.lower().startswith("## connected entities"):
            break
        match = re.match(r"^[-*+]\s+(.+)$", line)
        if not match:
            continue
        item = match.group(1).strip()
        if not item:
            continue
        norm = _normalize_line(item)
        if norm not in seen:
            seen.add(norm)
            bullets.append(item)

    return bullets


# ---------------------------------------------------------------------------
# Active memory loading helpers
# ---------------------------------------------------------------------------


async def _load_active_memories(user_id: uuid.UUID, db: AsyncSession) -> list[MemoryModel]:
    """
    Load active memories (deferring heavy embeddings/tsvector):
    - Non-episodic: not superseded AND currently valid (`valid_to IS NULL OR valid_to > now`)
    - Episodic: not superseded (completed past events remain part of RECENT.md)
    """
    now = datetime.now(timezone.utc)
    stmt = (
        select(MemoryModel)
        .options(defer(MemoryModel.embedding), defer(MemoryModel.content_tsv))
        .where(
            MemoryModel.user_id == user_id,
            MemoryModel.superseded_by_id.is_(None),
            or_(
                MemoryModel.kind == MemoryKind.EPISODIC,
                MemoryModel.valid_to.is_(None),
                MemoryModel.valid_to > now,
            ),
        )
        .order_by(MemoryModel.importance_score.desc(), MemoryModel.created_at.desc())
    )
    return list((await db.execute(stmt)).scalars().all())


async def _load_relations_for_memory_ids(
    user_id: uuid.UUID,
    memory_ids: list[uuid.UUID],
    db: AsyncSession,
) -> list[str]:
    if not memory_ids:
        return []
    now = datetime.now(timezone.utc)
    edges = list(
        (
            await db.execute(
                select(MemoryEdgeModel).where(
                    MemoryEdgeModel.user_id == user_id,
                    MemoryEdgeModel.memory_id.in_(memory_ids),
                    or_(MemoryEdgeModel.valid_to.is_(None), MemoryEdgeModel.valid_to > now),
                )
            )
        )
        .scalars()
        .all()
    )
    if not edges:
        return []

    entity_ids = {e.subject_id for e in edges} | {e.object_id for e in edges}
    entities = {
        ent.id: ent.canonical_name
        for ent in (
            await db.execute(
                select(EntityModel).where(
                    EntityModel.user_id == user_id,
                    EntityModel.id.in_(entity_ids),
                )
            )
        )
        .scalars()
        .all()
    }
    seen_rel: set[tuple[str, str, str]] = set()
    lines: list[str] = []
    for edge in edges:
        subj = entities.get(edge.subject_id)
        obj = entities.get(edge.object_id)
        if not subj or not obj:
            continue
        key = (subj, edge.predicate, obj)
        if key in seen_rel:
            continue
        seen_rel.add(key)
        lines.append(f"- **{subj}** —`{edge.predicate}`→ **{obj}**")
    return lines


def _partition_memories(memories: list[MemoryModel]) -> tuple[
    list[MemoryModel],
    list[MemoryModel],
    list[MemoryModel],
    dict[str, list[MemoryModel]],
]:
    core: list[MemoryModel] = []
    procedural: list[MemoryModel] = []
    episodic: list[MemoryModel] = []
    topics: dict[str, list[MemoryModel]] = defaultdict(list)

    for mem in memories:
        if mem.kind == MemoryKind.CORE:
            core.append(mem)
        elif mem.kind == MemoryKind.PROCEDURAL:
            procedural.append(mem)
        elif mem.kind == MemoryKind.EPISODIC:
            episodic.append(mem)
        else:
            topics[primary_topic_slug(mem.tags)].append(mem)

    episodic.sort(key=lambda m: (m.valid_from or m.created_at), reverse=True)
    return core, procedural, episodic, topics


# ---------------------------------------------------------------------------
# Compilers
# ---------------------------------------------------------------------------


def _compile_editable_doc(
    *,
    title: str,
    subtitle: str,
    memories: list[MemoryModel],
    relation_lines: list[str] | None = None,
) -> tuple[str, str]:
    bullets = [m.content.strip() for m in memories if m.content and m.content.strip()]
    lines = [f"# {title}", "", f"> {subtitle}", ""]
    if bullets:
        lines.extend(f"- {b}" for b in bullets)
    else:
        lines.append("<!-- Add bullet points below (e.g. - Lives in San Francisco) -->")
    if relation_lines:
        lines.extend(["", "---", "", "## Connected Entities", *relation_lines])
    content = "\n".join(lines).rstrip() + "\n"
    return content, compute_bullets_hash(bullets)


def _compile_recent_doc(episodic: list[MemoryModel]) -> tuple[str, str]:
    lines = [
        "# Recent Events",
        "",
        "> Read-only timeline of active episodic memories (newest first).",
    ]
    by_month: dict[str, list[MemoryModel]] = defaultdict(list)
    for m in episodic:
        dt = m.valid_from or m.created_at
        month_key = dt.strftime("%Y-%m") if isinstance(dt, datetime) else "Unknown"
        by_month[month_key].append(m)

    if not by_month:
        lines.extend(["", "_No episodic events recorded yet._"])
    else:
        for month in sorted(by_month.keys(), reverse=True):
            lines.extend(["", f"## {month}"])
            for m in by_month[month]:
                dt = m.valid_from or m.created_at
                day_str = dt.strftime("%Y-%m-%d") if isinstance(dt, datetime) else ""
                prefix = f"**{day_str}:** " if day_str else ""
                lines.append(f"- {prefix}{m.content.strip()}")

    content = "\n".join(lines).rstrip() + "\n"
    return content, compute_bullets_hash([m.content for m in episodic])


def _compile_working_memory_md(
    core: list[MemoryModel],
    procedural: list[MemoryModel],
    episodic: list[MemoryModel],
    topics: dict[str, list[MemoryModel]],
    max_tokens: int = DEFAULT_WORKING_MEMORY_MAX_TOKENS,
) -> tuple[str, str]:
    """Compile token-budgeted MEMORY.md (Tier-1 Hot Working Memory)."""
    header = "# MEMORY.md — Working Memory Index\n"

    core_lines = [f"- {m.content.strip()}" for m in core]
    style_lines = [f"- {m.content.strip()}" for m in procedural]

    # Sort topic files by memory count desc, then alphabetically
    ordered_topics = sorted(topics.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    topic_lines = []
    for slug, mems in ordered_topics:
        preview = mems[0].content.strip()
        if len(preview) > 78:
            preview = preview[:77].rstrip() + "…"
        noun = "memory" if len(mems) == 1 else "memories"
        topic_lines.append(f"- `topics/{slug}.md` ({len(mems)} {noun}) — {preview}")

    recent_lines = []
    for m in episodic[:5]:
        dt = m.valid_from or m.created_at
        day_str = dt.strftime("%Y-%m-%d") if isinstance(dt, datetime) else ""
        recent_lines.append(f"- {day_str + ': ' if day_str else ''}{m.content.strip()}")

    def _assemble(r_lines: list[str], t_lines: list[str], s_lines: list[str], c_lines: list[str]) -> str:
        sections = [header.rstrip()]
        if c_lines:
            sections.append("## Core Identity (`USER.md`)\n" + "\n".join(c_lines))
        if s_lines:
            sections.append("## Style & Workflow (`STYLE.md`)\n" + "\n".join(s_lines))
        if t_lines:
            sections.append("## Topic Files\n" + "\n".join(t_lines))
        if r_lines:
            sections.append("## Recent Highlights (`RECENT.md`)\n" + "\n".join(r_lines))
        if len(sections) == 1:
            sections.append("_No active memories yet._")
        return "\n\n".join(sections) + "\n"

    # Enforce strict token budget by trimming lowest-priority sections first
    r_curr = list(recent_lines)
    t_curr = list(topic_lines)
    s_curr = list(style_lines)
    c_curr = list(core_lines)

    compiled = _assemble(r_curr, t_curr, s_curr, c_curr)
    while count_tokens(compiled) > max_tokens and r_curr:
        r_curr.pop()
        compiled = _assemble(r_curr, t_curr, s_curr, c_curr)
    while count_tokens(compiled) > max_tokens and t_curr:
        t_curr.pop()
        compiled = _assemble(r_curr, t_curr, s_curr, c_curr)
    while count_tokens(compiled) > max_tokens and s_curr:
        s_curr.pop()
        compiled = _assemble(r_curr, t_curr, s_curr, c_curr)
    while count_tokens(compiled) > max_tokens and c_curr:
        c_curr.pop()
        compiled = _assemble(r_curr, t_curr, s_curr, c_curr)

    digest = hashlib.sha256(compiled.encode("utf-8")).hexdigest()[:16]
    return compiled, digest


# ---------------------------------------------------------------------------
# Public API: list, get, compile_working_memory_index, save
# ---------------------------------------------------------------------------


async def compile_working_memory_index(
    user_id: uuid.UUID,
    db: AsyncSession,
    max_tokens: int = DEFAULT_WORKING_MEMORY_MAX_TOKENS,
) -> str:
    """Return the token-budgeted MEMORY.md string for prompt injection (empty string if user has no memories)."""
    memories = await _load_active_memories(user_id, db)
    if not memories:
        return ""
    core, procedural, episodic, topics = _partition_memories(memories)
    compiled, _ = _compile_working_memory_md(core, procedural, episodic, topics, max_tokens=max_tokens)
    return compiled


async def list_memory_files(user_id: uuid.UUID, db: AsyncSession) -> list[dict[str, Any]]:
    memories = await _load_active_memories(user_id, db)
    core, procedural, episodic, topics = _partition_memories(memories)

    memory_md, memory_hash = _compile_working_memory_md(core, procedural, episodic, topics)
    user_md, user_hash = _compile_editable_doc(
        title="User Profile",
        subtitle="Core identity facts always available in working memory. Edit bullets and click Save & Sync.",
        memories=core,
    )
    style_md, style_hash = _compile_editable_doc(
        title="Style & Workflow",
        subtitle="Procedural instructions and response preferences. Edit bullets and click Save & Sync.",
        memories=procedural,
    )
    recent_md, recent_hash = _compile_recent_doc(episodic)

    files: list[dict[str, Any]] = [
        {
            "path": "MEMORY.md",
            "title": "MEMORY.md",
            "category": "index",
            "editable": False,
            "memory_count": len(memories),
            "token_count": count_tokens(memory_md),
            "hash": memory_hash,
        },
        {
            "path": "USER.md",
            "title": "USER.md",
            "category": "core",
            "editable": True,
            "memory_count": len(core),
            "token_count": count_tokens(user_md),
            "hash": user_hash,
        },
        {
            "path": "STYLE.md",
            "title": "STYLE.md",
            "category": "procedural",
            "editable": True,
            "memory_count": len(procedural),
            "token_count": count_tokens(style_md),
            "hash": style_hash,
        },
        {
            "path": "RECENT.md",
            "title": "RECENT.md",
            "category": "episodic",
            "editable": False,
            "memory_count": len(episodic),
            "token_count": count_tokens(recent_md),
            "hash": recent_hash,
        },
    ]

    for slug in sorted(topics.keys()):
        mems = topics[slug]
        doc, doc_hash = _compile_editable_doc(
            title=_title_from_slug(slug),
            subtitle=f"Active semantic memories tagged `{slug}`. Edit bullets and click Save & Sync.",
            memories=mems,
        )
        files.append(
            {
                "path": f"topics/{slug}.md",
                "title": f"{slug}.md",
                "category": "topic",
                "editable": True,
                "memory_count": len(mems),
                "token_count": count_tokens(doc),
                "hash": doc_hash,
            }
        )

    return files


async def get_memory_file(user_id: uuid.UUID, raw_path: str, db: AsyncSession) -> dict[str, Any]:
    path = normalize_memory_file_path(raw_path)
    memories = await _load_active_memories(user_id, db)
    core, procedural, episodic, topics = _partition_memories(memories)

    if path == "MEMORY.md":
        content, digest = _compile_working_memory_md(core, procedural, episodic, topics)
        return {
            "path": path,
            "title": "MEMORY.md",
            "editable": False,
            "content": content,
            "hash": digest,
            "memory_count": len(memories),
            "token_count": count_tokens(content),
        }

    if path == "USER.md":
        relations = await _load_relations_for_memory_ids(user_id, [m.id for m in core], db)
        content, digest = _compile_editable_doc(
            title="User Profile",
            subtitle="Core identity facts always available in working memory. Edit bullets and click Save & Sync.",
            memories=core,
            relation_lines=relations,
        )
        return {
            "path": path,
            "title": "USER.md",
            "editable": True,
            "content": content,
            "hash": digest,
            "memory_count": len(core),
            "token_count": count_tokens(content),
        }

    if path == "STYLE.md":
        content, digest = _compile_editable_doc(
            title="Style & Workflow",
            subtitle="Procedural instructions and response preferences. Edit bullets and click Save & Sync.",
            memories=procedural,
        )
        return {
            "path": path,
            "title": "STYLE.md",
            "editable": True,
            "content": content,
            "hash": digest,
            "memory_count": len(procedural),
            "token_count": count_tokens(content),
        }

    if path == "RECENT.md":
        content, digest = _compile_recent_doc(episodic)
        return {
            "path": path,
            "title": "RECENT.md",
            "editable": False,
            "content": content,
            "hash": digest,
            "memory_count": len(episodic),
            "token_count": count_tokens(content),
        }

    # topics/<slug>.md (also supports opening a brand-new empty topic file cleanly)
    slug = path[len("topics/") : -len(".md")]
    mems = topics.get(slug, [])
    relations = await _load_relations_for_memory_ids(user_id, [m.id for m in mems], db)
    subtitle = (
        "Active untagged semantic memories. Edit bullets and click Save & Sync."
        if slug == "general"
        else f"Active semantic memories tagged `{slug}`. Edit bullets and click Save & Sync."
    )
    content, digest = _compile_editable_doc(
        title=_title_from_slug(slug),
        subtitle=subtitle,
        memories=mems,
        relation_lines=relations,
    )
    return {
        "path": path,
        "title": f"{slug}.md",
        "editable": True,
        "content": content,
        "hash": digest,
        "memory_count": len(mems),
        "token_count": count_tokens(content),
    }


def _match_fuzzy_edits(
    unmatched_old: list[MemoryModel],
    unmatched_new: list[str],
    threshold: float = FUZZY_EDIT_THRESHOLD,
) -> tuple[list[tuple[MemoryModel, str]], list[MemoryModel], list[str]]:
    """Greedily pair removed & added bullets with SequenceMatcher similarity >= threshold."""
    scored_pairs: list[tuple[float, int, int]] = []
    for oi, old_mem in enumerate(unmatched_old):
        old_norm = _normalize_line(old_mem.content)
        for ni, new_text in enumerate(unmatched_new):
            ratio = SequenceMatcher(None, old_norm, _normalize_line(new_text)).ratio()
            if ratio >= threshold:
                scored_pairs.append((ratio, oi, ni))

    scored_pairs.sort(key=lambda t: t[0], reverse=True)
    used_old: set[int] = set()
    used_new: set[int] = set()
    edits: list[tuple[MemoryModel, str]] = []

    for _ratio, oi, ni in scored_pairs:
        if oi in used_old or ni in used_new:
            continue
        used_old.add(oi)
        used_new.add(ni)
        edits.append((unmatched_old[oi], unmatched_new[ni]))

    still_removed = [m for i, m in enumerate(unmatched_old) if i not in used_old]
    still_added = [t for i, t in enumerate(unmatched_new) if i not in used_new]
    return edits, still_removed, still_added


async def save_memory_file(
    *,
    user_id: uuid.UUID,
    raw_path: str,
    content: str,
    expected_hash: str | None,
    db: AsyncSession,
    embed_batch_fn: BatchEmbedFn | None = None,
) -> dict[str, Any]:
    """
    Bidirectionally sync an edited Markdown file back to Postgres in a single ACID transaction:
    - Enforces optimistic lock via `expected_hash` (raises MemoryFileConflictError -> 409)
    - Unchanged bullets: untouched
    - Fuzzy-edited bullets: versioned replacement + supersession of old row
    - Added bullets: batch-embedded `explicit` memories
    - Removed bullets: soft-archived via `valid_to = now()`
    """
    path = normalize_memory_file_path(raw_path)
    if path in ("MEMORY.md", "RECENT.md"):
        raise ValueError(f"{path} is a read-only compiled view. Edit USER.md, STYLE.md, or topics/<slug>.md instead.")

    memories = await _load_active_memories(user_id, db)
    core, procedural, _episodic, topics = _partition_memories(memories)

    if path == "USER.md":
        current_mems = core
        default_kind = "core"
        default_category = "fact"
        default_tags: list[str] = []
        default_importance = 8.5
    elif path == "STYLE.md":
        current_mems = procedural
        default_kind = "procedural"
        default_category = "preference"
        default_tags = []
        default_importance = 8.5
    else:
        slug = path[len("topics/") : -len(".md")]
        current_mems = topics.get(slug, [])
        default_kind = "semantic"
        default_category = "fact"
        default_tags = [] if slug == "general" else [slug]
        default_importance = 6.0

    current_bullets = [m.content.strip() for m in current_mems if m.content and m.content.strip()]
    current_hash = compute_bullets_hash(current_bullets)

    if expected_hash is not None and expected_hash != current_hash:
        fresh = await get_memory_file(user_id, path, db)
        raise MemoryFileConflictError(
            "This file changed in the background (e.g., via chat reflection). Reload to see the latest version.",
            current_file=fresh,
        )

    new_bullets = parse_editable_bullets(content)

    # Pass 1: Exact normalized matches
    old_by_norm: dict[str, list[MemoryModel]] = defaultdict(list)
    for m in current_mems:
        old_by_norm[_normalize_line(m.content)].append(m)

    unchanged_count = 0
    unmatched_new: list[str] = []
    matched_old_ids: set[uuid.UUID] = set()

    for bullet in new_bullets:
        norm = _normalize_line(bullet)
        bucket = old_by_norm.get(norm)
        if bucket:
            matched_mem = bucket.pop(0)
            matched_old_ids.add(matched_mem.id)
            unchanged_count += 1
        else:
            unmatched_new.append(bullet)

    unmatched_old = [m for m in current_mems if m.id not in matched_old_ids]

    # Pass 2: Fuzzy edits -> versioned update (supersede old row)
    edits, removed_mems, added_bullets = _match_fuzzy_edits(unmatched_old, unmatched_new)

    # Batch-embed all edited + added texts BEFORE opening write mutations
    texts_to_embed = [new_txt for _, new_txt in edits] + list(added_bullets)
    vectors: list[list[float]] = []
    if texts_to_embed:
        active_embed = embed_batch_fn or embed_texts
        vectors = await active_embed(texts_to_embed)

    now = datetime.now(timezone.utc)
    updated_count = 0
    created_count = 0
    archived_count = 0

    try:
        vec_idx = 0
        # Apply versioned updates atomically
        for old_mem, new_text in edits:
            vec = vectors[vec_idx]
            vec_idx += 1
            replacement = await create_memory(
                MemoryCreate(
                    content=new_text,
                    memory_type="explicit",
                    kind=old_mem.kind.value if hasattr(old_mem.kind, "value") else default_kind,
                    memory_category=old_mem.memory_category or default_category,
                    source="manual",
                    tags=list(old_mem.tags or default_tags),
                    importance_score=old_mem.importance_score,
                    valid_from=now,
                ),
                vec,
                user_id,
                db,
                bypass_similarity_check=True,
                commit=False,
            )
            new_id = replacement["memory"].id
            await update_memory(
                old_mem.id,
                MemoryUpdate(
                    superseded_by_id=new_id,
                    superseded_at=now,
                    valid_to=old_mem.valid_to or now,
                ),
                None,
                user_id,
                db,
                commit=False,
            )
            updated_count += 1

        # Apply newly added bullets
        for added_text in added_bullets:
            vec = vectors[vec_idx]
            vec_idx += 1
            res = await create_memory(
                MemoryCreate(
                    content=added_text,
                    memory_type="explicit",
                    kind=default_kind,
                    memory_category=default_category,
                    source="manual",
                    tags=list(default_tags),
                    importance_score=default_importance,
                    valid_from=now,
                ),
                vec,
                user_id,
                db,
                commit=False,
            )
            if not res["is_duplicate"]:
                created_count += 1

        # Soft-archive removed bullets via valid_to = now()
        for old_mem in removed_mems:
            await update_memory(
                old_mem.id,
                MemoryUpdate(valid_to=now),
                None,
                user_id,
                db,
                commit=False,
            )
            archived_count += 1

        await db.commit()
    except Exception:
        await db.rollback()
        raise

    fresh_file = await get_memory_file(user_id, path, db)
    return {
        "file": fresh_file,
        "diff": {
            "created": created_count,
            "updated": updated_count,
            "archived": archived_count,
            "unchanged": unchanged_count,
        },
    }
