from __future__ import annotations

import asyncio
import logging
from typing import List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.db_models import AgentRunModel, ConversationModel, MessageModel, UserModel
from app.harness.types import ReflectionInput, TokenDeltaEvent
from app.middleware.auth import get_current_user
from app.models import (
    AgentRunList,
    AgentRunRead,
    AgentRunStepRead,
    ChatRequest,
    ConversationCreate,
    ConversationRead,
    ConversationUpdate,
    MemoryCreate,
    Message,
    SummarizeRequest,
    TitleFromMessageRequest,
)
from app.services.db_service import (
    db_create_conversation,
    db_create_message,
    db_delete_conversation as db_delete_conversation_service,
    db_get_all_conversations as db_get_all_conversations_service,
    db_get_conversation,
    db_get_conversation_messages,
    db_update_conversation as db_update_conversation_service,
)
from app.services.embedding_service import embed_text
from app.services.llm_service import (
    get_title as get_title_service,
    reflection as reflection_service,
    run_chat_turn,
    summarize_conversation as summarize_conversation_service,
)
from app.services.memory_service import create_memory as create_memory_service
from app.services.run_metrics_service import summarize_agent_runs
from app.services.transcript_service import search_conversation_transcripts

logger = logging.getLogger(__name__)

chat_router = APIRouter(
    prefix="/api/chat",
    tags=["chat"],
)


@chat_router.get("/transcripts/search")
async def search_transcripts(
    query: str = Query(min_length=1),
    limit: int = Query(default=10, ge=1, le=50),
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await search_conversation_transcripts(query, user.id, db, limit=limit)


def _agent_run_to_read(run: AgentRunModel) -> AgentRunRead:
    ordered_steps = sorted(run.steps or [], key=lambda s: (s.step_order, s.started_at))
    return AgentRunRead(
        id=run.id,
        conversation_id=run.conversation_id,
        mode=run.mode,
        intent=run.intent,
        retrieval_query=run.retrieval_query,
        retry_count=run.retry_count or 0,
        retrieved_memories=list(run.retrieved_memories or []),
        total_ms=run.total_ms,
        ttft_ms=run.ttft_ms,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        cost_usd=run.cost_usd,
        created_at=run.created_at,
        steps=[
            AgentRunStepRead(
                id=s.id,
                step_name=s.step_name,
                step_order=s.step_order,
                started_at=s.started_at,
                duration_ms=s.duration_ms,
                metadata=dict(s.step_metadata or {}),
            )
            for s in ordered_steps
        ],
    )


@chat_router.post("")
@chat_router.post("/")
async def chat(
    request_body: ChatRequest,
    http_request: Request,
    stream_format: Optional[str] = Query(
        default=None,
        description="Set to 'sse' (or send Accept: text/event-stream) for structured RunEvent SSE streaming.",
    ),
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        await db_get_conversation(request_body.conversation_id, user.id, db)

        user_query = MessageModel(
            content=request_body.user_message,
            role="user",
            conversation_id=request_body.conversation_id,
        )
        await db_create_message(user_query, db)

        accept_header = (http_request.headers.get("accept") or "").lower()
        use_sse = (stream_format == "sse") or ("text/event-stream" in accept_header)

        async def stream():
            state_out: dict = {}
            try:
                async for event in run_chat_turn(
                    user=user,
                    conversation_id=request_body.conversation_id,
                    user_message=request_body.user_message,
                    mode=request_body.mode,
                    state_out=state_out,
                ):
                    if use_sse:
                        yield event.to_sse()
                        await asyncio.sleep(0)
                    elif isinstance(event, TokenDeltaEvent):
                        yield event.delta
                        await asyncio.sleep(0)
            finally:
                turn_state = state_out.get("turn_state")
                text = turn_state.assistant_response if turn_state else ""
                if text:
                    assistant_response = MessageModel(
                        content=text,
                        role="assistant",
                        conversation_id=request_body.conversation_id,
                    )
                    await db_create_message(assistant_response, db)
                    try:
                        reflection_input = ReflectionInput(
                            user_id=user.id,
                            user_message=request_body.user_message,
                            conversation_id=request_body.conversation_id,
                            assistant_response=text,
                            retrieval_results=turn_state.retrieval_results,
                            trigger_run_id=turn_state.config.run_id,
                            online_memory_changes=turn_state.online_memory_changes,
                        )
                        asyncio.create_task(reflection_service(reflection_input))
                    except Exception:
                        logger.exception(
                            "Failed to schedule reflection for conversation_id=%s user_id=%s",
                            request_body.conversation_id,
                            user.id,
                        )

        return StreamingResponse(
            stream(),
            media_type="text/event-stream" if use_sse else "text/plain",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error chatting: {str(e)}")


@chat_router.get("/conversation/{conversation_id}/runs")
async def get_conversation_runs(
    conversation_id: uuid.UUID,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> List[AgentRunRead]:
    """Return persisted agent run traces (with step spans) for a conversation."""
    try:
        await db_get_conversation(conversation_id, user.id, db)
        result = await db.execute(
            select(AgentRunModel)
            .options(selectinload(AgentRunModel.steps))
            .where(
                AgentRunModel.conversation_id == conversation_id,
                AgentRunModel.user_id == user.id,
            )
            .order_by(AgentRunModel.created_at.asc())
        )
        runs = result.scalars().all()
        return [_agent_run_to_read(run) for run in runs]
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# Declared before /runs/{run_id} so the static path is matched first.
@chat_router.get("/runs")
async def list_runs(
    limit: int = Query(50, ge=1, le=200, description="Most recent runs to return; the summary covers all runs."),
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AgentRunList:
    """Return the user's most recent run traces plus aggregate metrics over all of their runs."""
    try:
        result = await db.execute(
            select(AgentRunModel)
            .options(selectinload(AgentRunModel.steps))
            .where(AgentRunModel.user_id == user.id)
            .order_by(AgentRunModel.created_at.desc())
            .limit(limit)
        )
        return AgentRunList(
            runs=[_agent_run_to_read(run) for run in result.scalars().all()],
            summary=await summarize_agent_runs(user.id, db),
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@chat_router.get("/runs/{run_id}")
async def get_run_by_id(
    run_id: uuid.UUID,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AgentRunRead:
    """Return a single persisted agent run trace by UUID."""
    try:
        result = await db.execute(
            select(AgentRunModel)
            .options(selectinload(AgentRunModel.steps))
            .where(AgentRunModel.id == run_id, AgentRunModel.user_id == user.id)
        )
        run = result.scalar_one_or_none()
        if run is None:
            raise HTTPException(status_code=404, detail="Agent run not found")
        return _agent_run_to_read(run)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@chat_router.post("/conversation")
async def create_conversation(
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        conversation_model = ConversationModel(user_id=user.id)
        conversation_response = await db_create_conversation(conversation_model, db)
        conversation = ConversationCreate(
            id=conversation_response.id,
            title=conversation_response.title or None,
            messages=[],
            user_id=conversation_response.user_id,
            created_at=conversation_response.created_at,
            updated_at=conversation_response.updated_at,
        )
        return JSONResponse({"conversation": conversation.model_dump(mode="json")})
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error creating conversation: {str(e)}")


@chat_router.post("/conversation/summarize")
async def summarize_conversation(
    request: SummarizeRequest,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        if len(request.messages) == 0:
            raise HTTPException(status_code=400, detail="No messages provided")

        if request.conversation_id:
            await db_get_conversation(request.conversation_id, user.id, db)

        summary = await summarize_conversation_service(request.messages)

        if not summary or not summary.get("summary_short"):
            if request.create_memory:
                raise HTTPException(status_code=400, detail="No meaningful summary could be created")
            return JSONResponse(
                {
                    "summary": None,
                    "message": "No memory could be extracted from this conversation",
                    "memory": None,
                    "memory_created": False,
                }
            )

        if request.create_memory:
            embedding = await embed_text(summary["summary_short"])
            memory = MemoryCreate(
                content=summary["summary_short"],
                summary_long=summary["summary_long"],
                memory_type="implicit",
                source="chat",
                conversation_id=request.conversation_id,
                tags=summary.get("tags", []),
                memory_category=summary.get("memory_category"),
            )
            result = await create_memory_service(memory, embedding, user.id, db)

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
                    "summary": summary,
                    "message": message,
                    "memory": result["memory"].model_dump(mode="json"),
                    "memory_created": not result["is_duplicate"],
                    "is_duplicate": result["is_duplicate"],
                }
            )

        return JSONResponse(
            {
                "summary": summary,
                "message": "Memory not created",
                "memory": None,
                "memory_created": False,
            }
        )
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error summarizing conversation: {str(e)}")


@chat_router.get("/conversation/{conversation_id}/messages")
async def get_chat_history(
    conversation_id: uuid.UUID,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        await db_get_conversation(conversation_id, user.id, db)
        messages = await db_get_conversation_messages(conversation_id, db)
        messages_list = [
            Message(
                id=m.id,
                content=m.content,
                role=m.role.value if hasattr(m.role, "value") else m.role,
                conversation_id=m.conversation_id,
                created_at=m.created_at,
                updated_at=m.updated_at,
            )
            for m in messages
        ]
        return JSONResponse({"messages": [m.model_dump(mode="json") for m in messages_list]})
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@chat_router.get("/conversation/all")
async def get_all_conversations(
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        conversations = await db_get_all_conversations_service(user.id, db)
        conversations_list = [
            ConversationRead(
                id=c.id,
                title=c.title or None,
                messages=[],
                user_id=c.user_id,
                created_at=c.created_at,
                updated_at=c.updated_at,
            )
            for c in conversations
        ]
        return JSONResponse({"conversations": [c.model_dump(mode="json") for c in conversations_list]})
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@chat_router.get("/conversation/{conversation_id}")
async def get_conversation(
    conversation_id: uuid.UUID,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        conversation = await db_get_conversation(conversation_id, user.id, db)
        conversation_read = ConversationRead(
            id=conversation.id,
            title=conversation.title or None,
            messages=[],
            user_id=conversation.user_id,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
        )
        return JSONResponse({"conversation": conversation_read.model_dump(mode="json")})
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@chat_router.delete("/conversation/{conversation_id}")
async def delete_conversation(
    conversation_id: uuid.UUID,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        await db_delete_conversation_service(conversation_id, user.id, db)
        return JSONResponse({"message": "Conversation deleted successfully"})
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@chat_router.put("/conversation/{conversation_id}")
async def update_conversation(
    conversation_id: uuid.UUID,
    update: ConversationUpdate,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        if update.title is None:
            raise HTTPException(status_code=400, detail="Title is required")
        await db_update_conversation_service(conversation_id, update.title, user.id, db)
        return JSONResponse({"message": "Conversation title updated successfully"})
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@chat_router.post("/conversation/{conversation_id}/title")
async def update_conversation_title(
    conversation_id: uuid.UUID,
    body: TitleFromMessageRequest,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        await db_get_conversation(conversation_id, user.id, db)
        title = await get_title_service(body.first_message)
        await db_update_conversation_service(conversation_id, title, user.id, db)
        return JSONResponse({"title": title})
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
