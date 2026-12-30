from __future__ import annotations

from unittest.mock import AsyncMock

from fastapi import FastAPI
import httpx
import pytest

from app.database import get_db
from app.harness.types import ReflectionBatchOutput, ReflectionOutput
from app.mcp.server import MCP_PROTOCOL_VERSION
from app.middleware.auth import get_current_user
from app.routers.apiKeyRoutes import api_key_router
from app.routers.mcpRoutes import mcp_router
from app.routers.portabilityRoutes import portability_router
from app.services.api_key_service import (
    authenticate_bearer_api_key,
    create_api_key,
    hash_api_key,
    revoke_api_key,
    validate_scopes,
)
from app.services.portability_service import (
    export_user_memories,
    import_memories,
    parse_chatgpt_export,
    parse_markdown_notes,
)
from tests.conftest import make_unit_vector


def test_api_key_scope_validation():
    assert validate_scopes(None) == ["memory:read", "memory:write"]
    assert validate_scopes(["memory:read", "memory:read"]) == ["memory:read"]
    with pytest.raises(ValueError, match="Unsupported scope"):
        validate_scopes(["memory:admin"])


async def test_api_key_lifecycle_auth_scopes_and_revocation(db_session, test_user):
    app = FastAPI()
    app.include_router(api_key_router)
    app.dependency_overrides[get_current_user] = lambda: test_user
    app.dependency_overrides[get_db] = lambda: db_session

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        create_res = await client.post(
            "/api/keys",
            json={"name": "Cursor MCP", "scopes": ["memory:read"]},
        )
        assert create_res.status_code == 200
        created = create_res.json()
        raw_key = created["api_key"]
        assert raw_key.startswith("coh_")
        assert created["key_prefix"] == raw_key[:12]
        assert created["scopes"] == ["memory:read"]

        # List never leaks plaintext or hash
        list_res = await client.get("/api/keys")
        assert list_res.status_code == 200
        listed = list_res.json()
        assert len(listed) == 1
        assert "api_key" not in listed[0]
        assert "key_hash" not in listed[0]

        # Valid read scope succeeds & updates last_used_at
        authed_user, key_row = await authenticate_bearer_api_key(
            f"Bearer {raw_key}", db_session, required_scope="memory:read"
        )
        assert authed_user.id == test_user.id
        assert key_row.key_hash == hash_api_key(raw_key)
        assert key_row.last_used_at is not None

        # Missing write scope -> 403
        with pytest.raises(Exception) as exc_info:
            await authenticate_bearer_api_key(f"Bearer {raw_key}", db_session, required_scope="memory:write")
        assert exc_info.value.status_code == 403

        # Revoke key -> subsequent auth returns 401
        del_res = await client.delete(f"/api/keys/{created['id']}")
        assert del_res.status_code == 200
        assert del_res.json()["revoked_at"] is not None

        with pytest.raises(Exception) as exc_info2:
            await authenticate_bearer_api_key(f"Bearer {raw_key}", db_session, required_scope="memory:read")
        assert exc_info2.value.status_code == 401


async def test_mcp_server_tools_resources_and_scope_enforcement(db_session, test_user, monkeypatch):
    monkeypatch.delenv("JINA_API_KEY", raising=False)

    # Deterministic embeddings per content string
    vec_map = {
        "Lives in Seattle": make_unit_vector(60),
        "Lives in San Francisco": make_unit_vector(60, secondary_index=61, secondary_weight=0.2),
        "Always reply in concise bullets": make_unit_vector(62),
        "where does user live": make_unit_vector(60),
    }

    async def fake_embed(text: str) -> list[float]:
        return vec_map.get(text, make_unit_vector(63))

    monkeypatch.setattr("app.mcp.server.embed_text", fake_embed)

    _, rw_key = await create_api_key(
        user_id=test_user.id,
        name="Full MCP",
        scopes=["memory:read", "memory:write"],
        db=db_session,
    )
    _, ro_key = await create_api_key(
        user_id=test_user.id,
        name="Readonly MCP",
        scopes=["memory:read"],
        db=db_session,
    )

    app = FastAPI()
    app.include_router(mcp_router)
    app.dependency_overrides[get_db] = lambda: db_session

    rw_headers = {"Authorization": f"Bearer {rw_key}"}
    ro_headers = {"Authorization": f"Bearer {ro_key}"}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        # Discovery metadata
        meta = await client.get("/mcp")
        assert meta.status_code == 200
        assert meta.json()["protocolVersion"] == MCP_PROTOCOL_VERSION

        # Unauthenticated POST rejected
        unauth = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert unauth.status_code == 401

        # Initialize + notification
        init_res = await client.post("/mcp", headers=rw_headers, json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert init_res.status_code == 200
        assert init_res.json()["result"]["serverInfo"]["name"] == "coherence-memory"

        notif_res = await client.post("/mcp", headers=rw_headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert notif_res.status_code == 202

        # Tools list
        tools_res = await client.post("/mcp", headers=rw_headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool_names = {t["name"] for t in tools_res.json()["result"]["tools"]}
        assert {
            "recall_memories",
            "remember_fact",
            "update_memory",
            "get_memory_history",
            "list_recent_memories",
            "get_memory_graph",
            "read_memory_file",
            "search_conversations",
            "fetch_conversation",
        } == tool_names

        # Read-only key cannot call write tool remember_fact
        forbidden = await client.post(
            "/mcp",
            headers=ro_headers,
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "remember_fact", "arguments": {"content": "Lives in Seattle"}},
            },
        )
        assert forbidden.json()["error"]["code"] == -32003

        # Store 2 memories via MCP (1 core + 1 procedural)
        rem1 = await client.post(
            "/mcp",
            headers=rw_headers,
            json={
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "remember_fact",
                    "arguments": {
                        "content": "Lives in Seattle",
                        "memory_category": "fact",
                        "kind": "core",
                        "tags": ["location"],
                        "importance_score": 9.0,
                    },
                },
            },
        )
        mem1_id = rem1.json()["result"]["structuredContent"]["memory"]["id"]
        assert rem1.json()["result"]["structuredContent"]["memory"]["source"] == "mcp"

        await client.post(
            "/api/mcp",
            headers=rw_headers,
            json={
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "remember_fact",
                    "arguments": {
                        "content": "Always reply in concise bullets",
                        "memory_category": "preference",
                        "kind": "procedural",
                    },
                },
            },
        )

        # Version-update mem1 atomically via MCP
        upd = await client.post(
            "/mcp",
            headers=rw_headers,
            json={
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "update_memory",
                    "arguments": {"memory_id": mem1_id, "new_content": "Lives in San Francisco"},
                },
            },
        )
        mem2_id = upd.json()["result"]["structuredContent"]["memory"]["id"]
        assert mem2_id != mem1_id

        # get_memory_history shows both versions
        hist = await client.post(
            "/mcp",
            headers=ro_headers,
            json={
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "get_memory_history", "arguments": {"memory_id": mem2_id}},
            },
        )
        versions = hist.json()["result"]["structuredContent"]["versions"]
        assert [v["content"] for v in versions] == ["Lives in Seattle", "Lives in San Francisco"]

        # recall_memories finds only the active updated version
        rec = await client.post(
            "/mcp",
            headers=ro_headers,
            json={
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {"name": "recall_memories", "arguments": {"query": "where does user live"}},
            },
        )
        recalled_ids = [m["id"] for m in rec.json()["result"]["structuredContent"]["memories"]]
        assert mem2_id in recalled_ids
        assert mem1_id not in recalled_ids

        # resources/list + resources/read (memory://profile & memory://recent)
        rlist = await client.post("/mcp", headers=ro_headers, json={"jsonrpc": "2.0", "id": 9, "method": "resources/list"})
        uris = {r["uri"] for r in rlist.json()["result"]["resources"]}
        assert uris == {
            "memory://profile",
            "memory://recent",
            "memory://files/MEMORY.md",
            "memory://files/USER.md",
            "memory://files/STYLE.md",
        }

        prof = await client.post(
            "/mcp",
            headers=ro_headers,
            json={"jsonrpc": "2.0", "id": 10, "method": "resources/read", "params": {"uri": "memory://profile"}},
        )
        prof_text = prof.json()["result"]["contents"][0]["text"]
        assert "Lives in San Francisco" in prof_text
        assert "Always reply in concise bullets" in prof_text


def test_parse_markdown_notes_extracts_headings_as_tags_and_skips_code_fences():
    md = """
# Core Profile
- Lives in San Francisco and builds AI agents

## Preferences
- Prefers concise technical bullet points

```python
# Should be ignored
x = 1
```

## Events
1. Completed a 5-mile trail run in Marin
"""
    items = parse_markdown_notes(md)
    assert len(items) == 3
    assert items[0].kind == "core" and items[0].tags == ["core-profile"]
    assert items[1].memory_category == "preference" and items[1].tags == ["preferences"]
    assert items[2].kind == "episodic" and items[2].memory_category == "event"


def test_parse_chatgpt_export_follows_current_node_branch():
    sample = [
        {
            "title": "Coffee & SF Move",
            "current_node": "n3",
            "mapping": {
                "root": {"id": "root", "parent": None, "children": ["n1"], "message": None},
                "n1": {
                    "id": "n1",
                    "parent": "root",
                    "children": ["n2", "n_abandoned"],
                    "message": {"author": {"role": "user"}, "content": {"parts": ["I moved to SF!"]}},
                },
                "n_abandoned": {
                    "id": "n_abandoned",
                    "parent": "n1",
                    "children": [],
                    "message": {"author": {"role": "assistant"}, "content": {"parts": ["Old abandoned branch"]}},
                },
                "n2": {
                    "id": "n2",
                    "parent": "n1",
                    "children": ["n3"],
                    "message": {"author": {"role": "assistant"}, "content": {"parts": ["Congrats on SF!"]}},
                },
                "n3": {
                    "id": "n3",
                    "parent": "n2",
                    "children": [],
                    "message": {"author": {"role": "user"}, "content": {"parts": ["I love pour-over coffee."]}},
                },
            },
        }
    ]
    convs = parse_chatgpt_export(sample)
    assert len(convs) == 1
    assert convs[0]["title"] == "Coffee & SF Move"
    assert [m["content"] for m in convs[0]["messages"]] == [
        "I moved to SF!",
        "Congrats on SF!",
        "I love pour-over coffee.",
    ]


async def test_portability_export_and_import_roundtrip_all_formats(db_session, test_user):
    # Deterministic distinct embeddings by index
    counter = {"i": 70}
    memo_vecs: dict[str, list[float]] = {}

    async def fake_batch_embed(texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            if t not in memo_vecs:
                counter["i"] += 1
                memo_vecs[t] = make_unit_vector(counter["i"])
            out.append(memo_vecs[t])
        return out

    # 1. Import Markdown notes
    md_report = await import_memories(
        fmt="markdown",
        data="# Core Profile\n- Works at Acme Corp in San Francisco\n## Preferences\n- Loves spicy Sichuan food",
        user_id=test_user.id,
        db=db_session,
        embed_batch_fn=fake_batch_embed,
    )
    assert md_report["memories_created"] == 2
    assert md_report["duplicates_skipped"] == 0

    # Re-importing same Markdown is 100% deduplicated
    md_repeat = await import_memories(
        fmt="markdown",
        data="# Core Profile\n- Works at Acme Corp in San Francisco\n## Preferences\n- Loves spicy Sichuan food",
        user_id=test_user.id,
        db=db_session,
        embed_batch_fn=fake_batch_embed,
    )
    assert md_repeat["memories_created"] == 0
    assert md_repeat["duplicates_skipped"] == 2

    # 2. Export in all 3 formats (JSON, Markdown, System Prompt)
    json_bundle = await export_user_memories(test_user.id, db_session, fmt="json")
    assert json_bundle["version"] == "2.0"
    assert json_bundle["stats"]["memories"] == 2

    md_export = await export_user_memories(test_user.id, db_session, fmt="markdown")
    assert "# Coherence Memory Export" in md_export
    assert "Acme Corp" in md_export

    sys_prompt = await export_user_memories(test_user.id, db_session, fmt="system_prompt")
    assert "<user_memory_profile>" in sys_prompt
    assert "Acme Corp" in sys_prompt

    # 3. Round-trip Coherence JSON import -> duplicates skipped cleanly
    json_report = await import_memories(
        fmt="coherence_json",
        data=json_bundle,
        user_id=test_user.id,
        db=db_session,
        embed_batch_fn=fake_batch_embed,
    )
    assert json_report["memories_created"] == 0
    assert json_report["duplicates_skipped"] == 2

    # 4. Import ChatGPT conversations.json with mocked LLM provider
    fake_provider = AsyncMock()
    fake_provider.parse_structured.return_value = (
        ReflectionBatchOutput(
            actions=[
                ReflectionOutput(
                    action="create",
                    reasoning="Durable hobby from ChatGPT history",
                    memory_content="Reads hard sci-fi novels before bed",
                    memory_category="preference",
                    kind="semantic",
                    tags=["reading", "sci-fi"],
                    importance_score=7.0,
                )
            ]
        ),
        None,
    )
    chatgpt_sample = [
        {
            "title": "Book recs",
            "current_node": "u1",
            "mapping": {
                "u1": {
                    "id": "u1",
                    "parent": None,
                    "children": [],
                    "message": {"author": {"role": "user"}, "content": {"parts": ["I read hard sci-fi before bed."]}},
                }
            },
        }
    ]
    gpt_report = await import_memories(
        fmt="chatgpt_json",
        data=chatgpt_sample,
        user_id=test_user.id,
        db=db_session,
        provider=fake_provider,
        embed_batch_fn=fake_batch_embed,
    )
    assert gpt_report["conversations_parsed"] == 1
    assert gpt_report["memories_created"] == 1
    assert gpt_report["created_memories"][0]["source"] == "import"

    # 5. Verify REST endpoint static route priority
    app = FastAPI()
    app.include_router(portability_router)
    app.dependency_overrides[get_current_user] = lambda: test_user
    app.dependency_overrides[get_db] = lambda: db_session
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        exp_res = await client.get("/api/memory/export?format=system_prompt")
        assert exp_res.status_code == 200
        assert "<user_memory_profile>" in exp_res.text
        assert "sci-fi" in exp_res.text


async def test_main_app_registers_phase5_routes_before_dynamic_memory_id(db_session, test_user):
    from app.main import app as main_app

    main_app.dependency_overrides[get_current_user] = lambda: test_user
    main_app.dependency_overrides[get_db] = lambda: db_session
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main_app), base_url="http://test") as client:
            assert (await client.get("/mcp")).status_code == 200
            assert (await client.get("/api/mcp")).status_code == 200
            assert (await client.get("/api/keys")).status_code == 200
            assert (await client.get("/api/memory/export?format=json")).status_code == 200
    finally:
        main_app.dependency_overrides.clear()


