from __future__ import annotations

import logging
import os
from pathlib import Path

from dotenv import load_dotenv

_load_env_path = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(_load_env_path)

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.database import AsyncSessionLocal, engine
from app.routers.apiKeyRoutes import api_key_router
from app.routers.authRoutes import auth_router
from app.routers.chatRoutes import chat_router
from app.routers.mcpRoutes import mcp_router
from app.routers.memoryFileRoutes import memory_file_router
from app.routers.memoryRoutes import memory_router
from app.routers.portabilityRoutes import portability_router
from app.services.db_service import db_reap_stale_mutation_jobs
from app.services.embedding_service import close_embedding_client
from app.services.llm_service import close_llm_client, stop_mutation_worker
from app.services.search_service import close_search_http_client, detect_search_backend
from app.services.transcript_service import detect_message_search_backend

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Coherence Memory Agent API",
    description="FastAPI application for Coherence v2 (Custom Async Harness + Postgres pgvector/BM25)",
    version="2.0.0",
)

cors_origins_env = os.getenv("CORS_ORIGINS", "http://localhost:5173")
cors_origins = [origin.strip() for origin in cors_origins_env.split(",")]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Return 500 with error detail in JSON so the client always sees the real error."""
    if isinstance(exc, HTTPException):
        raise exc
    return JSONResponse(
        status_code=500,
        content={"detail": f"Internal Server Error: {str(exc)}"},
    )


# Register static /api/memory/* routers before memory_router so /export, /import,
# and /files take priority over /api/memory/{memory_id}.
app.include_router(portability_router)
app.include_router(memory_file_router)
app.include_router(memory_router)
app.include_router(auth_router)
app.include_router(chat_router)
app.include_router(api_key_router)
app.include_router(mcp_router)


@app.on_event("startup")
async def startup_event():
    try:
        async with AsyncSessionLocal() as session:
            await detect_search_backend(session, force_refresh=True)
            await detect_message_search_backend(session, force_refresh=True)
            await db_reap_stale_mutation_jobs(session)
    except Exception as exc:
        logger.warning("Startup DB initialization warning: %s", exc)


@app.on_event("shutdown")
async def shutdown_event():
    try:
        await stop_mutation_worker()
    except Exception as exc:
        logger.warning("Error stopping mutation worker: %s", exc)

    for closer in (close_search_http_client, close_embedding_client, close_llm_client):
        try:
            await closer()
        except Exception as exc:
            logger.warning("Error closing async client %s: %s", closer.__name__, exc)

    await engine.dispose()


@app.get("/")
async def root():
    return {"message": "Welcome to Coherence Memory Agent API", "version": "2.0.0"}


@app.get("/health")
async def health():
    return {"status": "ok"}
