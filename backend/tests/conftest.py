from __future__ import annotations

import math
import os
from pathlib import Path
import sys

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Ensure backend/ is on sys.path for `import app`
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import normalize_async_database_url
from app.db_models import EMBEDDING_DIM, UserModel
from app.services.auth_service import hash_password


def make_unit_vector(basis_index: int, secondary_index: int | None = None, secondary_weight: float = 0.0) -> list[float]:
    """Build a deterministic unit-norm 1536-dim vector for exact cosine similarity tests."""
    vec = [0.0] * EMBEDDING_DIM
    vec[basis_index] = 1.0
    if secondary_index is not None and secondary_weight != 0.0:
        vec[secondary_index] = secondary_weight
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec]


def _get_test_db_url() -> str | None:
    return os.getenv("TEST_DATABASE_URL")


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    """
    Provide an isolated AsyncSession connected to a real pgvector Postgres instance
    (configured via TEST_DATABASE_URL). Skips cleanly when TEST_DATABASE_URL is unset.
    """
    raw_url = _get_test_db_url()
    if not raw_url:
        pytest.skip("TEST_DATABASE_URL not set; skipping Postgres/pgvector integration tests")

    url, connect_args = normalize_async_database_url(raw_url)
    test_engine = create_async_engine(url, connect_args=connect_args, future=True)
    session_factory = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        # Ensure pgvector extension exists (Alembic migration should already be applied)
        has_memories = (
            await session.execute(
                text("SELECT to_regclass('public.memories') IS NOT NULL")
            )
        ).scalar()
        if not has_memories:
            pytest.skip("v2 schema not migrated in TEST_DATABASE_URL; run `alembic upgrade head`")
        yield session

    await test_engine.dispose()


@pytest_asyncio.fixture
async def test_user(db_session: AsyncSession) -> UserModel:
    """Create a fresh isolated user per integration test and cascade-clean after."""
    from app.utils.ids import uuid7

    uid = uuid7()
    suffix = uid.hex[-12:]
    user = UserModel(
        id=uid,
        email=f"test-{suffix}@coherence.test",
        username=f"test_{suffix}",
        password=hash_password("testpass123"),
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    try:
        yield user
    finally:
        await db_session.rollback()
        existing = await db_session.get(UserModel, uid)
        if existing:
            await db_session.delete(existing)
            await db_session.commit()
