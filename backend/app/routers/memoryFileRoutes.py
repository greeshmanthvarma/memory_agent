"""REST endpoints for Two-Tier Compiled Markdown Memory files (/api/memory/files)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.db_models import UserModel
from app.middleware.auth import get_current_user
from app.services.memory_file_service import (
    MemoryFileConflictError,
    get_memory_file,
    list_memory_files,
    save_memory_file,
)

memory_file_router = APIRouter(
    prefix="/api/memory/files",
    tags=["memory-files"],
)


class MemoryFileSaveRequest(BaseModel):
    content: str
    expected_hash: Optional[str] = None


@memory_file_router.get("")
@memory_file_router.get("/")
async def list_files_endpoint(
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    files = await list_memory_files(user.id, db)
    return {"files": files}


@memory_file_router.get("/{file_path:path}")
async def get_file_endpoint(
    file_path: str,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await get_memory_file(user.id, file_path, db)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@memory_file_router.put("/{file_path:path}")
async def save_file_endpoint(
    file_path: str,
    body: MemoryFileSaveRequest,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await save_memory_file(
            user_id=user.id,
            raw_path=file_path,
            content=body.content,
            expected_hash=body.expected_hash,
            db=db,
        )
    except MemoryFileConflictError as exc:
        return JSONResponse(
            status_code=409,
            content={"detail": str(exc), "current_file": exc.current_file},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
