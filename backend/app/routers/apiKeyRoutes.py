"""REST endpoints for managing user-scoped MCP / integration API keys."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.db_models import ApiKeyModel, UserModel
from app.middleware.auth import get_current_user
from app.services.api_key_service import create_api_key, list_api_keys, revoke_api_key

api_key_router = APIRouter(
    prefix="/api/keys",
    tags=["api-keys"],
)


class ApiKeyCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    scopes: List[str] = Field(default_factory=lambda: ["memory:read", "memory:write"])


class ApiKeyRead(BaseModel):
    id: uuid.UUID
    name: str
    key_prefix: str
    scopes: List[str]
    last_used_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    created_at: datetime


class ApiKeyCreateResponse(ApiKeyRead):
    api_key: str  # Plaintext returned ONCE on creation


def _to_read(row: ApiKeyModel) -> ApiKeyRead:
    return ApiKeyRead(
        id=row.id,
        name=row.name,
        key_prefix=row.key_prefix,
        scopes=list(row.scopes or []),
        last_used_at=row.last_used_at,
        revoked_at=row.revoked_at,
        created_at=row.created_at,
    )


@api_key_router.post("", response_model=ApiKeyCreateResponse)
@api_key_router.post("/", response_model=ApiKeyCreateResponse)
async def create_key_endpoint(
    body: ApiKeyCreateRequest,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        row, raw_key = await create_api_key(
            user_id=user.id,
            name=body.name,
            scopes=body.scopes,
            db=db,
        )
        base = _to_read(row)
        return ApiKeyCreateResponse(**base.model_dump(), api_key=raw_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@api_key_router.get("", response_model=List[ApiKeyRead])
@api_key_router.get("/", response_model=List[ApiKeyRead])
async def list_keys_endpoint(
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = await list_api_keys(user.id, db)
    return [_to_read(r) for r in rows]


@api_key_router.delete("/{key_id}")
async def revoke_key_endpoint(
    key_id: uuid.UUID,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        row = await revoke_api_key(key_id, user.id, db)
        return {"message": "API key revoked", "id": str(row.id), "revoked_at": row.revoked_at.isoformat()}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
