from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI
import httpx
import pytest
from sqlalchemy import select

from app.database import get_db
from app.db_models import MemoryModel
from app.harness.tools import MemoryToolRegistry
from app.mcp.server import handle_mcp_jsonrpc
from app.middleware.auth import get_current_user
from app.models import MemoryCreate
from app.routers.memoryFileRoutes import memory_file_router
from app.services.api_key_service import create_api_key
from app.services.db_service import db_get_all_memories, db_get_memory_history
from app.services.graph_service import (
    ExtractedEdge,
    ExtractedEntity,
    GraphExtractionOutput,
    upsert_memory_graph,
)
from app.services.memory_file_service import (
    MemoryFileConflictError,
    compile_working_memory_index,
    count_tokens,
    get_memory_file,
    list_memory_files,
    normalize_memory_file_path,
    parse_editable_bullets,
    primary_topic_slug,
    save_memory_file,
)
from app.services.memory_service import create_memory, get_memory_by_query
from tests.conftest import make_unit_vector


# ---------------------------------------------------------------------------
# Fast unit tests
# ---------------------------------------------------------------------------


def test_normalize_memory_file_path_validation():
    assert normalize_memory_file_path("memory.md") == "MEMORY.md"
    assert normalize_memory_file_path("/USER.md") == "USER.md"
    assert normalize_memory_file_path("style.md") == "STYLE.md"
    assert normalize_memory_file_path("recent.md") == "RECENT.md"
    assert normalize_memory_file_path("topics/Food_Notes.md") == "topics/food_notes.md"

    for bad in ("", "../secrets.md", "topics/../USER.md", "topics/bad slug.md", "random.md", "topics/.md"):
        with pytest.raises(ValueError):
            normalize_memory_file_path(bad)


def test_primary_topic_slug_and_parse_editable_bullets():
    assert primary_topic_slug(["Food & Diet", "coffee"]) == "food-diet"
    assert primary_topic_slug([]) == "general"

    md = """
# Food

> Editable topic

- Vegetarian who loves spicy ramen
* Avoids peanut oil
- vegetarian who loves spicy ramen

```markdown
- Inside code fence should be ignored
```

---

## Connected Entities
- **User** —`LIKES`→ **Ramen**
"""
    bullets = parse_editable_bullets(md)
    assert bullets == [
        "Vegetarian who loves spicy ramen",
        "Avoids peanut oil",
    ]


# ---------------------------------------------------------------------------
# Real Postgres 16 + pgvector integration tests
# ---------------------------------------------------------------------------


async def test_compiled_markdown_views_and_token_budget(db_session, test_user):
    m_core = (
        await create_memory(
            MemoryCreate(content="Lives in San Francisco", kind="core", memory_category="fact", importance_score=9.5),
            make_unit_vector(90),
            test_user.id,
            db_session,
        )
    )["memory"]
    await create_memory(
        MemoryCreate(content="Prefers terse bullet points", kind="procedural", memory_category="preference", importance_score=9.0),
        make_unit_vector(91),
        test_user.id,
        db_session,
    )
    m_food = (
        await create_memory(
            MemoryCreate(
                content="Loves Sichuan mapo tofu",
                kind="semantic",
                memory_category="preference",
                tags=["food", "diet"],
                importance_score=7.5,
            ),
            make_unit_vector(92),
            test_user.id,
            db_session,
        )
    )["memory"]
    await create_memory(
        MemoryCreate(content="Ran a 10K in Golden Gate Park", kind="episodic", memory_category="event"),
        make_unit_vector(93),
        test_user.id,
        db_session,
    )

    # Link an entity relation to m_food so Connected Entities renders in topics/food.md
    await upsert_memory_graph(
        memory_id=m_food.id,
        user_id=test_user.id,
        extraction=GraphExtractionOutput(
            entities=[
                ExtractedEntity(canonical_name="User", entity_type="person"),
                ExtractedEntity(canonical_name="Sichuan Mapo Tofu", entity_type="food"),
            ],
            edges=[ExtractedEdge(subject="User", predicate="LIKES", object="Sichuan Mapo Tofu")],
        ),
        db=db_session,
        commit=True,
    )

    files = await list_memory_files(test_user.id, db_session)
    paths = [f["path"] for f in files]
    assert paths[:4] == ["MEMORY.md", "USER.md", "STYLE.md", "RECENT.md"]
    assert "topics/food.md" in paths
    # Multi-tag memory only appears under its primary tag (food), not diet
    assert "topics/diet.md" not in paths

    working_md = await compile_working_memory_index(test_user.id, db_session, max_tokens=1000)
    assert count_tokens(working_md) <= 1000
    assert "Lives in San Francisco" in working_md
    assert "Prefers terse bullet points" in working_md
    assert "`topics/food.md`" in working_md
    assert "Loves Sichuan mapo tofu" not in working_md  # Compact index only!

    food_doc = await get_memory_file(test_user.id, "topics/food.md", db_session)
    assert "- Loves Sichuan mapo tofu" in food_doc["content"]
    assert "## Connected Entities" in food_doc["content"]
    assert "LIKES" in food_doc["content"]

    recent_doc = await get_memory_file(test_user.id, "RECENT.md", db_session)
    assert "Ran a 10K in Golden Gate Park" in recent_doc["content"]
    assert m_core.content not in recent_doc["content"]


async def test_bidirectional_diff_sync_supersession_soft_archive_and_409_conflict(db_session, test_user, monkeypatch):
    monkeypatch.delenv("JINA_API_KEY", raising=False)

    m_keep = (
        await create_memory(
            MemoryCreate(content="Vegetarian diet", kind="semantic", tags=["food"]),
            make_unit_vector(100),
            test_user.id,
            db_session,
        )
    )["memory"]
    m_edit = (
        await create_memory(
            MemoryCreate(content="Drinks oat milk espresso every morning", kind="semantic", tags=["food"]),
            make_unit_vector(101),
            test_user.id,
            db_session,
        )
    )["memory"]
    m_archive = (
        await create_memory(
            MemoryCreate(content="Allergic to shellfish at sushi spots", kind="semantic", tags=["food"]),
            make_unit_vector(102),
            test_user.id,
            db_session,
        )
    )["memory"]

    initial = await get_memory_file(test_user.id, "topics/food.md", db_session)
    embedded_texts: list[str] = []

    async def fake_batch_embed(texts: list[str]) -> list[list[float]]:
        embedded_texts.extend(texts)
        return [make_unit_vector(110 + i) for i in range(len(texts))]

    # Save edits: keep m_keep unchanged, fuzzy-edit m_edit, soft-archive m_archive, add 1 brand-new bullet
    edited_md = """# Food

- Vegetarian diet
- Drinks ceremonial Uji matcha every morning
- Loves homemade sourdough focaccia on weekends
"""
    res = await save_memory_file(
        user_id=test_user.id,
        raw_path="topics/food.md",
        content=edited_md,
        expected_hash=initial["hash"],
        db=db_session,
        embed_batch_fn=fake_batch_embed,
    )
    assert res["diff"] == {"created": 1, "updated": 1, "archived": 1, "unchanged": 1}
    # Only the 1 edited + 1 added bullets were embedded (unchanged bullet skipped!)
    assert len(embedded_texts) == 2

    # Edited memory preserved full supersession history!
    history = await db_get_memory_history(m_edit.id, test_user.id, db_session)
    assert len(history) == 2
    assert history[0].id == m_edit.id and history[0].superseded_by_id == history[1].id
    assert "matcha" in history[1].content

    # Removed bullet was SOFT-ARCHIVED (still exists in Postgres with valid_to <= now, hidden from active queries!)
    archived_row = await db_session.get(MemoryModel, m_archive.id)
    assert archived_row is not None
    assert archived_row.valid_to is not None and archived_row.valid_to <= datetime.now(timezone.utc)

    active_all = await db_get_all_memories(test_user.id, db_session)
    active_ids = {m.id for m in active_all}
    assert m_keep.id in active_ids
    assert m_archive.id not in active_ids
    assert m_edit.id not in active_ids

    # Soft-archived memory does NOT appear in hybrid search either
    hits = await get_memory_by_query("shellfish allergy", make_unit_vector(102), test_user.id, db_session)
    assert m_archive.id not in [h["memory"].id for h in hits]

    # Optimistic lock: reusing stale `initial["hash"]` raises MemoryFileConflictError
    with pytest.raises(MemoryFileConflictError) as exc_info:
        await save_memory_file(
            user_id=test_user.id,
            raw_path="topics/food.md",
            content="- Something else",
            expected_hash=initial["hash"],
            db=db_session,
            embed_batch_fn=fake_batch_embed,
        )
    assert exc_info.value.current_file["hash"] == res["file"]["hash"]

    # Read-only MEMORY.md rejects writes
    with pytest.raises(ValueError, match="read-only"):
        await save_memory_file(
            user_id=test_user.id,
            raw_path="MEMORY.md",
            content="- Nope",
            expected_hash=None,
            db=db_session,
            embed_batch_fn=fake_batch_embed,
        )


async def test_memory_files_rest_409_harness_tool_and_mcp_resources(db_session, test_user):
    await create_memory(
        MemoryCreate(content="Lives in Mission District SF", kind="core", memory_category="fact"),
        make_unit_vector(120),
        test_user.id,
        db_session,
    )
    await create_memory(
        MemoryCreate(content="Enjoys weekend trail running", kind="semantic", tags=["fitness"]),
        make_unit_vector(121),
        test_user.id,
        db_session,
    )

    # 1. REST router (including main_app route priority before /{memory_id} + 409 Conflict)
    from app.main import app as main_app

    main_app.dependency_overrides[get_current_user] = lambda: test_user
    main_app.dependency_overrides[get_db] = lambda: db_session
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main_app), base_url="http://test") as client:
            list_res = await client.get("/api/memory/files")
            assert list_res.status_code == 200
            assert any(f["path"] == "topics/fitness.md" for f in list_res.json()["files"])

            get_res = await client.get("/api/memory/files/topics/fitness.md")
            assert get_res.status_code == 200
            assert "trail running" in get_res.json()["content"]

            conflict_res = await client.put(
                "/api/memory/files/topics/fitness.md",
                json={"content": "- Edited", "expected_hash": "stale-etag-0000"},
            )
            assert conflict_res.status_code == 409
            assert "current_file" in conflict_res.json()
    finally:
        main_app.dependency_overrides.clear()

    # 2. Agentic Harness MemoryToolRegistry read_memory_file
    @asynccontextmanager
    async def shared_session():
        yield db_session

    registry = MemoryToolRegistry(user_id=test_user.id, session_factory=shared_session)
    tool_text, _ = await registry.execute("read_memory_file", {"path": "topics/fitness.md"})
    assert "trail running" in tool_text

    # 3. MCP tool read_memory_file & MCP resource memory://files/MEMORY.md
    key_row, _ = await create_api_key(
        user_id=test_user.id,
        name="MD MCP",
        scopes=["memory:read"],
        db=db_session,
    )
    mcp_tool_res = await handle_mcp_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "read_memory_file", "arguments": {"path": "topics/fitness.md"}},
        },
        user=test_user,
        api_key=key_row,
        db=db_session,
    )
    assert "trail running" in mcp_tool_res["result"]["content"][0]["text"]

    mcp_res = await handle_mcp_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "resources/read",
            "params": {"uri": "memory://files/MEMORY.md"},
        },
        user=test_user,
        api_key=key_row,
        db=db_session,
    )
    md_text = mcp_res["result"]["contents"][0]["text"]
    assert "Lives in Mission District SF" in md_text
    assert "`topics/fitness.md`" in md_text
