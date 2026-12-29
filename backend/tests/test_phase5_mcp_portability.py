from __future__ import annotations

from unittest.mock import AsyncMock

from fastapi import FastAPI
import httpx
import pytest

from app.database import get_db
from app.middleware.auth import get_current_user
from app.routers.apiKeyRoutes import api_key_router
from app.services.api_key_service import (
    authenticate_bearer_api_key,
    create_api_key,
    hash_api_key,
    revoke_api_key,
    validate_scopes,
)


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
