from __future__ import annotations

from typing import List
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.db_models import MemoryMutationQueueModel, UserModel
from app.middleware.auth import get_current_user
from app.models import Memory, MemoryCreate, MemoryMutationQueue, MemoryUpdate
from app.services.consolidation_service import consolidate_episodic_memories
from app.services.db_service import (
    db_get_all_memories as db_get_all_memories_service,
    db_get_memory_by_id as db_get_memory_by_id_service,
    db_get_memory_history as db_get_memory_history_service,
)
from app.services.embedding_service import embed_text
from app.services.graph_service import get_user_memory_graph
from app.services.memory_service import (
    create_memory as create_memory_service,
    db_memory_to_memory,
    delete_memory as delete_memory_service,
    discard_mutation_job as discard_mutation_job_service,
    get_memory_by_query as get_memory_by_query_service,
    update_memory as update_memory_service,
)
from app.state_models import ReflectionOutput

memory_router = APIRouter(
    prefix="/api/memory",
    tags=["memory"],
)


@memory_router.post("/create")
async def create_memory(
    memory: MemoryCreate,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    bypass_similarity_check: bool = Query(False, description="Skip similarity check for duplicate memories"),
):
    try:
        dense_embedding = await embed_text(memory.content)
        result = await create_memory_service(
            memory,
            dense_embedding,
            user.id,
            db,
            bypass_similarity_check=bypass_similarity_check,
        )

        if result["is_duplicate"]:
            message = (
                "Memory already exists (exact match found)"
                if result["duplicate_type"] == "exact"
                else "Similar memory already exists"
            )
        else:
            message = "Memory created successfully"

        return JSONResponse(
            {
                "memory": result["memory"].model_dump(mode="json"),
                "message": message,
                "is_duplicate": result["is_duplicate"],
                "duplicate_type": result["duplicate_type"],
            }
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@memory_router.get("/related")
async def get_memory_by_query(
    query: str = Query(..., description="Search query to find related memories"),
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> List[dict]:
    try:
        dense_query_vector = await embed_text(query)
        return await get_memory_by_query_service(query, dense_query_vector, user.id, db)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@memory_router.get("")
@memory_router.get("/")
async def get_all_memories(
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> List[Memory]:
    try:
        memories = await db_get_all_memories_service(user.id, db)
        return [db_memory_to_memory(memory) for memory in memories]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@memory_router.post("/mutation-queue/{job_id}/discard")
async def discard_mutation_job(
    job_id: uuid.UUID,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        result = await discard_mutation_job_service(job_id, user.id, db)
        return JSONResponse(result)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@memory_router.get("/mutation-queue")
async def get_mutation_queue(
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        result = await db.execute(
            select(MemoryMutationQueueModel)
            .where(MemoryMutationQueueModel.user_id == user.id)
            .order_by(MemoryMutationQueueModel.created_at.desc())
            .limit(1)
        )
        row = result.scalars().first()
        if row is None:
            return None

        return MemoryMutationQueue(
            id=row.id,
            payload=ReflectionOutput(**row.payload),
            status=row.status,
            before_memory_ids=list(row.before_memory_ids or []),
            after_memory_ids=list(row.after_memory_ids or []),
            retry_count=row.retry_count or 0,
            created_at=row.created_at,
            finished_at=row.finished_at,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@memory_router.get("/graph")
async def get_memory_graph(
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await get_user_memory_graph(user.id, db)


@memory_router.post("/consolidate")
async def consolidate_memories(
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await consolidate_episodic_memories(user.id, db)


@memory_router.get("/{memory_id}/history")
async def get_memory_history(
    memory_id: uuid.UUID,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> List[Memory]:
    try:
        versions = await db_get_memory_history_service(memory_id, user.id, db)
        return [db_memory_to_memory(memory) for memory in versions]
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@memory_router.get("/{memory_id}")
async def get_memory_by_id(
    memory_id: uuid.UUID,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Memory:
    try:
        memory = await db_get_memory_by_id_service(memory_id, user.id, db)
        return db_memory_to_memory(memory)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@memory_router.patch("/{memory_id}")
async def update_memory(
    memory_id: uuid.UUID,
    memory: MemoryUpdate,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Memory:
    try:
        embedding = await embed_text(memory.content) if memory.content is not None else None
        return await update_memory_service(memory_id, memory, embedding, user.id, db)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@memory_router.delete("/{memory_id}")
async def delete_memory(
    memory_id: uuid.UUID,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        await delete_memory_service(memory_id, user.id, db)
        return JSONResponse({"message": "Memory deleted successfully"})
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
