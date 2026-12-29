from __future__ import annotations

import os
from urllib.parse import urlparse, urlunparse

from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

load_dotenv()


def normalize_async_database_url(raw_url: str | None) -> tuple[str, dict]:
    """
    Normalize DATABASE_URL for SQLAlchemy + asyncpg:
    - Converts plain postgresql:// or postgres:// to postgresql+asyncpg://
    - Strips unsupported query params (e.g. Neon's channel_binding)
    - Enables TLS via connect_args={'ssl': True} for Neon or sslmode=require
    """
    original = (raw_url or "").strip()
    if not original:
        return "", {}

    normalized = original
    if normalized.startswith("postgres://"):
        normalized = "postgresql+asyncpg://" + normalized[len("postgres://") :]
    elif normalized.startswith("postgresql://"):
        normalized = "postgresql+asyncpg://" + normalized[len("postgresql://") :]

    connect_args: dict = {}
    parsed = urlparse(normalized)
    if parsed.query:
        normalized = urlunparse(parsed._replace(query=""))
    if "neon.tech" in original or "sslmode=require" in original.lower():
        connect_args["ssl"] = True
    if "neon.tech" in original or "-pooler" in original:
        # Avoid asyncpg prepared-statement plan invalidation across PgBouncer / schema changes
        connect_args["statement_cache_size"] = 0

    return normalized, connect_args


DB_ECHO = os.getenv("DB_ECHO", "false").lower() == "true"
DATABASE_URL, _connect_args = normalize_async_database_url(os.getenv("DATABASE_URL"))

engine = create_async_engine(
    DATABASE_URL or "postgresql+asyncpg://postgres:postgres@localhost:5433/coherence",
    echo=DB_ECHO,
    future=True,
    connect_args=_connect_args,
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)

Base = declarative_base()


async def get_db() -> AsyncSession:
    """FastAPI dependency yielding an async SQLAlchemy session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
