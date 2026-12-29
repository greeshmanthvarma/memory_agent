from __future__ import annotations

from unittest.mock import AsyncMock

from fastapi import FastAPI
import httpx
import pytest

from app.database import get_db
from app.mcp.server import MCP_PROTOCOL_VERSION
from app.middleware.auth import get_current_user
from app.routers.apiKeyRoutes import api_key_router
from app.routers.mcpRoutes import mcp_router
from app.services.api_key_service import (
    authenticate_bearer_api_key,
    create_api_key,
    hash_api_key,
    revoke_api_key,
    validate_scopes,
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
        assert {"recall_memories", "remember_fact", "update_memory", "get_memory_history", "list_recent_memories", "get_memory_graph"} == tool_names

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
        assert uris == {"memory://profile", "memory://recent"}

        prof = await client.post(
            "/mcp",
            headers=ro_headers,
            json={"jsonrpc": "2.0", "id": 10, "method": "resources/read", "params": {"uri": "memory://profile"}},
        )
        prof_text = prof.json()["result"]["contents"][0]["text"]
        assert "Lives in San Francisco" in prof_text
        assert "Always reply in concise bullets" in prof_text

