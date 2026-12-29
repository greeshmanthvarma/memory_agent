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
from app.graph import compile_graph
from app.routers.authRoutes import auth_router
from app.routers.chatRoutes import chat_router
from app.routers.memoryRoutes import memory_router
from app.services.db_service import db_reap_stale_mutation_jobs
from app.services.embedding_service import close_embedding_client
from app.services.llm_service import close_llm_client, stop_mutation_worker
from app.services.search_service import close_search_http_client, detect_search_backend

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Coherence Memory Agent API",
    description="FastAPI application for Coherence Memory Agent (v2 — Postgres pgvector + BM25/FTS)",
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


app.include_router(memory_router)
app.include_router(auth_router)
app.include_router(chat_router)


@app.on_event("startup")
async def startup_event():
    graph, pool = await compile_graph()
    app.state.graph = graph
    app.state.checkpointer_pool = pool

    try:
        async with AsyncSessionLocal() as session:
            await detect_search_backend(session, force_refresh=True)
            await db_reap_stale_mutation_jobs(session)
    except Exception as e:
        logger.warning("Startup DB initialization warning: %s", e)


@app.on_event("shutdown")
async def shutdown_event():
    try:
        await stop_mutation_worker()
    except Exception as e:
        logger.warning("Error stopping mutation worker: %s", e)

    for closer in (close_search_http_client, close_embedding_client, close_llm_client):
        try:
            await closer()
        except Exception as e:
            logger.warning("Error closing async client %s: %s", closer.__name__, e)

    pool = getattr(app.state, "checkpointer_pool", None)
    if pool:
        await pool.close()
    await engine.dispose()


@app.get("/")
async def root():
    return {"message": "Welcome to Coherence Memory Agent API", "version": "2.0.0"}


@app.get("/health")
async def health():
    return {"status": "ok"}
