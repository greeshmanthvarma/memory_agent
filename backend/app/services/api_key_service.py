"""
Scoped API key management for Coherence's Remote MCP Server and external integrations.

Security model:
- Keys use the `coh_` prefix + 32 URL-safe random bytes (~256 bits of entropy).
- Only the first 12 characters (`key_prefix`) and the hex SHA-256 digest (`key_hash`)
  are persisted in `api_keys`. Plaintext keys are returned once at creation time.
- Revocation sets `revoked_at` (soft revoke for auditability).
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import secrets
import uuid

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.db_models import ApiKeyModel, UserModel

KEY_PREFIX_TAG = "coh_"
ALLOWED_SCOPES: frozenset[str] = frozenset({"memory:read", "memory:write"})


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_raw_api_key() -> tuple[str, str, str]:
    """Return (raw_key, key_prefix, key_hash)."""
    raw_key = f"{KEY_PREFIX_TAG}{secrets.token_urlsafe(32)}"
    return raw_key, raw_key[:12], hash_api_key(raw_key)


def validate_scopes(scopes: list[str] | None) -> list[str]:
    if not scopes:
        return ["memory:read", "memory:write"]
    normalized = []
    for s in scopes:
        clean = str(s).strip()
        if clean not in ALLOWED_SCOPES:
            raise ValueError(f"Unsupported scope '{clean}'. Allowed: {sorted(ALLOWED_SCOPES)}")
        if clean not in normalized:
            normalized.append(clean)
    return normalized


async def create_api_key(
    *,
    user_id: uuid.UUID,
    name: str,
    scopes: list[str] | None,
    db: AsyncSession,
) -> tuple[ApiKeyModel, str]:
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("API key name cannot be empty")
    if len(clean_name) > 120:
        raise ValueError("API key name must be at most 120 characters")

    valid_scopes = validate_scopes(scopes)
    raw_key, key_prefix, key_hash = generate_raw_api_key()

    row = ApiKeyModel(
        user_id=user_id,
        name=clean_name,
        key_prefix=key_prefix,
        key_hash=key_hash,
        scopes=valid_scopes,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row, raw_key


async def list_api_keys(user_id: uuid.UUID, db: AsyncSession) -> list[ApiKeyModel]:
    result = await db.execute(
        select(ApiKeyModel)
        .where(ApiKeyModel.user_id == user_id)
        .order_by(ApiKeyModel.created_at.desc())
    )
    return list(result.scalars().all())


async def revoke_api_key(key_id: uuid.UUID, user_id: uuid.UUID, db: AsyncSession) -> ApiKeyModel:
    result = await db.execute(
        select(ApiKeyModel).where(
            ApiKeyModel.id == key_id,
            ApiKeyModel.user_id == user_id,
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise LookupError("API key not found")
    if row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(row)
    return row


async def authenticate_bearer_api_key(
    authorization: str | None,
    db: AsyncSession,
    required_scope: str | None = None,
) -> tuple[UserModel, ApiKeyModel]:
    """Validate `Authorization: Bearer coh_...` and optionally enforce a scope."""
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization header")
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(status_code=401, detail="Authorization header must use Bearer scheme")

    raw_key = parts[1].strip()
    if not raw_key.startswith(KEY_PREFIX_TAG):
        raise HTTPException(status_code=401, detail="Invalid API key format")

    digest = hash_api_key(raw_key)
    key_row = (
        await db.execute(select(ApiKeyModel).where(ApiKeyModel.key_hash == digest))
    ).scalar_one_or_none()

    if key_row is None or key_row.revoked_at is not None:
        raise HTTPException(status_code=401, detail="Invalid or revoked API key")

    if required_scope and required_scope not in (key_row.scopes or []):
        raise HTTPException(status_code=403, detail=f"API key missing required scope: {required_scope}")

    user = (
        await db.execute(select(UserModel).where(UserModel.id == key_row.user_id))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=401, detail="API key owner not found")

    key_row.last_used_at = datetime.now(timezone.utc)
    await db.commit()
    return user, key_row


async def get_mcp_auth_context(
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> tuple[UserModel, ApiKeyModel]:
    """FastAPI dependency authenticating an MCP client via Bearer API key."""
    return await authenticate_bearer_api_key(authorization, db)
