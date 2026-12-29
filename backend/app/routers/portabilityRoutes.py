"""REST endpoints for portable memory Export (JSON/Markdown/System Prompt) and Import."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.db_models import UserModel
from app.middleware.auth import get_current_user
from app.services.portability_service import (
    ExportFormat,
    ImportFormat,
    export_user_memories,
    import_memories,
)

portability_router = APIRouter(
    prefix="/api/memory",
    tags=["memory-portability"],
)


class MemoryImportRequest(BaseModel):
    format: ImportFormat
    data: Any
    max_conversations: int = Field(default=25, ge=1, le=100)


@portability_router.get("/export")
async def export_memories_endpoint(
    format: ExportFormat = Query("json", description="Export format: json | markdown | system_prompt"),
    include_superseded: bool = Query(False, description="Include historical superseded memory versions"),
    download: bool = Query(False, description="Attach Content-Disposition filename header"),
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        exported = await export_user_memories(
            user.id,
            db,
            fmt=format,
            include_superseded=include_superseded,
        )
        headers: dict[str, str] = {}
        if format == "json":
            if download:
                headers["Content-Disposition"] = 'attachment; filename="coherence-memories.json"'
            return JSONResponse(content=exported, headers=headers)

        ext = "md" if format == "markdown" else "txt"
        media_type = "text/markdown; charset=utf-8" if format == "markdown" else "text/plain; charset=utf-8"
        if download:
            headers["Content-Disposition"] = f'attachment; filename="coherence-memories.{ext}"'
        return PlainTextResponse(content=str(exported), media_type=media_type, headers=headers)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Export failed: {exc}")


@portability_router.post("/import")
async def import_memories_endpoint(
    body: MemoryImportRequest,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        report = await import_memories(
            fmt=body.format,
            data=body.data,
            user_id=user.id,
            db=db,
            max_conversations=body.max_conversations,
        )
        return JSONResponse(content=report)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Import failed: {exc}")
