"""
Deterministic Demo Persona Seeder for Coherence v2 (Postgres + pgvector).

Usage:
  cd backend
  uv run python -m scripts.seed_demo            # idempotent seed (skips if Demo already exists)
  uv run python -m scripts.seed_demo --reset    # wipes Demo user data and re-seeds fresh
  uv run python -m scripts.seed_demo --fake-embeddings --reset  # offline deterministic vectors
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import math
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import select

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from app.database import AsyncSessionLocal, engine  # noqa: E402
from app.db_models import (  # noqa: E402
    ConversationModel,
    EMBEDDING_DIM,
    EntityModel,
    MemoryEdgeModel,
    MemoryKind,
    MemoryModel,
    MemorySource,
    MemoryType,
    MessageModel,
    MessageRole,
    UserModel,
)
from app.services.auth_service import hash_password  # noqa: E402
from app.services.embedding_service import close_embedding_client, embed_texts  # noqa: E402


def _deterministic_fake_embedding(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """Produce a unit-normalized deterministic vector for offline/CI seeding."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    values = []
    for i in range(dim):
        byte_val = digest[i % len(digest)]
        angle = (byte_val / 255.0) * math.pi * 2.0 + (i * 0.017)
        values.append(math.sin(angle))
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


async def seed_demo(reset: bool = False, fake_embeddings: bool = False) -> None:
    now = datetime.now(timezone.utc)

    async with AsyncSessionLocal() as db:
        existing = (
            await db.execute(select(UserModel).where(UserModel.username == "Demo"))
        ).scalar_one_or_none()

        if existing and not reset:
            print(f"[seed_demo] Demo user already exists (id={existing.id}). Pass --reset to re-seed.")
            return

        if existing and reset:
            await db.delete(existing)
            await db.commit()
            print("[seed_demo] Deleted previous Demo user and cascaded data.")

        demo_user = UserModel(
            email="demo@coherence.dev",
            username="Demo",
            password=hash_password("demo1234"),
        )
        db.add(demo_user)
        await db.flush()

        # Sample conversation
        conv = ConversationModel(
            user_id=demo_user.id,
            title="Weekend plans and San Francisco move",
        )
        db.add(conv)
        await db.flush()

        db.add_all(
            [
                MessageModel(
                    conversation_id=conv.id,
                    role=MessageRole.USER,
                    content="I just wrapped up my move from Austin to San Francisco and started at Meridian Labs!",
                    created_at=now - timedelta(days=14),
                ),
                MessageModel(
                    conversation_id=conv.id,
                    role=MessageRole.ASSISTANT,
                    content="Huge congrats on both the move to San Francisco and joining Meridian Labs! How is the new neighborhood treating you so far?",
                    created_at=now - timedelta(days=14) + timedelta(seconds=8),
                ),
            ]
        )

        # Memory definitions (bi-temporal, semantic, episodic, procedural, core)
        memory_specs = [
            # Index 0: Old superseded location (valid 2023-2025)
            {
                "key": "loc_old",
                "content": "Lived in Austin, Texas and worked as a backend engineer.",
                "summary_long": "Previously lived in Austin, Texas for two years working on distributed backend services before relocating.",
                "memory_type": MemoryType.IMPLICIT,
                "kind": MemoryKind.SEMANTIC,
                "memory_category": "fact",
                "source": MemorySource.CHAT,
                "tags": ["location", "career"],
                "importance_score": 7.5,
                "valid_from": now - timedelta(days=730),
                "valid_to": now - timedelta(days=15),
                "created_at": now - timedelta(days=180),
            },
            # Index 1: Current location (supersedes loc_old)
            {
                "key": "loc_current",
                "content": "Lives in San Francisco (Mission District) and works as a Staff AI Engineer at Meridian Labs.",
                "summary_long": "Recently relocated from Austin to the Mission District in San Francisco to join Meridian Labs as a Staff AI Engineer.",
                "memory_type": MemoryType.IMPLICIT,
                "kind": MemoryKind.CORE,
                "memory_category": "fact",
                "source": MemorySource.CHAT,
                "tags": ["location", "career", "san-francisco"],
                "importance_score": 9.5,
                "valid_from": now - timedelta(days=14),
                "valid_to": None,
                "created_at": now - timedelta(days=14),
                "conversation_id": conv.id,
            },
            {
                "key": "pref_style",
                "content": "Prefers concise, direct technical explanations using bullet points over long essays.",
                "summary_long": None,
                "memory_type": MemoryType.EXPLICIT,
                "kind": MemoryKind.PROCEDURAL,
                "memory_category": "preference",
                "source": MemorySource.MANUAL,
                "tags": ["communication", "style"],
                "importance_score": 8.5,
                "valid_from": now - timedelta(days=45),
                "valid_to": None,
                "created_at": now - timedelta(days=45),
            },
            {
                "key": "pref_food",
                "content": "Vegetarian who loves specialty pour-over coffee, ramen, and spicy Sichuan food.",
                "summary_long": "Follows a vegetarian diet and actively seeks out third-wave pour-over coffee shops, vegetarian ramen, and Sichuan cuisine.",
                "memory_type": MemoryType.EXPLICIT,
                "kind": MemoryKind.SEMANTIC,
                "memory_category": "preference",
                "source": MemorySource.MANUAL,
                "tags": ["food", "diet", "coffee"],
                "importance_score": 8.0,
                "valid_from": now - timedelta(days=60),
                "valid_to": None,
                "created_at": now - timedelta(days=60),
            },
            {
                "key": "pref_hobbies",
                "content": "Enjoys weekend trail running, coastal hiking, and reading sci-fi novels.",
                "summary_long": "Regularly hikes coastal trails on weekends, recently started trail running, and reads hard science fiction.",
                "memory_type": MemoryType.IMPLICIT,
                "kind": MemoryKind.SEMANTIC,
                "memory_category": "preference",
                "source": MemorySource.CHAT,
                "tags": ["hobbies", "outdoors", "reading"],
                "importance_score": 7.0,
                "valid_from": now - timedelta(days=30),
                "valid_to": None,
                "created_at": now - timedelta(days=30),
            },
            {
                "key": "event_tokyo",
                "content": "Traveled to Tokyo and Kyoto for two weeks, loved Koffee Mameya in Omotesando.",
                "summary_long": "Spent two weeks exploring Tokyo and Kyoto; highlighted Koffee Mameya in Omotesando as a favorite coffee experience.",
                "memory_type": MemoryType.IMPLICIT,
                "kind": MemoryKind.EPISODIC,
                "memory_category": "event",
                "source": MemorySource.CHAT,
                "tags": ["travel", "japan", "coffee"],
                "importance_score": 7.5,
                "valid_from": now - timedelta(days=90),
                "valid_to": now - timedelta(days=76),
                "created_at": now - timedelta(days=75),
            },
            {
                "key": "event_workout_1",
                "content": "Completed a 5-mile trail run across the Marin Headlands with coworker Alex.",
                "summary_long": None,
                "memory_type": MemoryType.IMPLICIT,
                "kind": MemoryKind.EPISODIC,
                "memory_category": "event",
                "source": MemorySource.CHAT,
                "tags": ["fitness", "running", "outdoors"],
                "importance_score": 6.0,
                "valid_from": now - timedelta(days=9),
                "valid_to": now - timedelta(days=9),
                "created_at": now - timedelta(days=9),
            },
            {
                "key": "event_workout_2",
                "content": "Did a pull workout focusing on weighted pull-ups and rows at the gym.",
                "summary_long": None,
                "memory_type": MemoryType.IMPLICIT,
                "kind": MemoryKind.EPISODIC,
                "memory_category": "event",
                "source": MemorySource.CHAT,
                "tags": ["fitness", "workout"],
                "importance_score": 5.5,
                "valid_from": now - timedelta(days=3),
                "valid_to": now - timedelta(days=3),
                "created_at": now - timedelta(days=3),
            },
        ]

        texts = [spec["content"] for spec in memory_specs]
        if fake_embeddings:
            embeddings = [_deterministic_fake_embedding(t) for t in texts]
        else:
            embeddings = await embed_texts(texts)

        created_by_key: dict[str, MemoryModel] = {}
        for spec, emb in zip(memory_specs, embeddings):
            mem = MemoryModel(
                user_id=demo_user.id,
                conversation_id=spec.get("conversation_id"),
                content=spec["content"],
                summary_long=spec["summary_long"],
                embedding=emb,
                memory_type=spec["memory_type"],
                kind=spec["kind"],
                memory_category=spec["memory_category"],
                source=spec["source"],
                tags=spec["tags"],
                importance_score=spec["importance_score"],
                valid_from=spec["valid_from"],
                valid_to=spec["valid_to"],
                created_at=spec["created_at"],
            )
            db.add(mem)
            await db.flush()
            created_by_key[spec["key"]] = mem

        # Link bi-temporal supersession: loc_old -> loc_current
        created_by_key["loc_old"].superseded_by_id = created_by_key["loc_current"].id
        created_by_key["loc_old"].superseded_at = now - timedelta(days=14)

        # Seed Knowledge Graph entities & edges
        entities_spec = [
            ("user", "User", "person", ["Demo"]),
            ("sf", "San Francisco", "location", ["SF", "Mission District"]),
            ("austin", "Austin", "location", ["Austin, TX"]),
            ("meridian", "Meridian Labs", "organization", ["Meridian"]),
            ("tokyo", "Tokyo", "location", ["Omotesando"]),
            ("alex", "Alex", "person", []),
        ]
        entities_by_key: dict[str, EntityModel] = {}
        for key, name, etype, aliases in entities_spec:
            ent = EntityModel(
                user_id=demo_user.id,
                canonical_name=name,
                entity_type=etype,
                aliases=aliases,
            )
            db.add(ent)
            await db.flush()
            entities_by_key[key] = ent

        db.add_all(
            [
                MemoryEdgeModel(
                    user_id=demo_user.id,
                    subject_id=entities_by_key["user"].id,
                    predicate="LIVED_IN",
                    object_id=entities_by_key["austin"].id,
                    memory_id=created_by_key["loc_old"].id,
                    valid_from=now - timedelta(days=730),
                    valid_to=now - timedelta(days=15),
                ),
                MemoryEdgeModel(
                    user_id=demo_user.id,
                    subject_id=entities_by_key["user"].id,
                    predicate="LIVES_IN",
                    object_id=entities_by_key["sf"].id,
                    memory_id=created_by_key["loc_current"].id,
                    valid_from=now - timedelta(days=14),
                ),
                MemoryEdgeModel(
                    user_id=demo_user.id,
                    subject_id=entities_by_key["user"].id,
                    predicate="WORKS_AT",
                    object_id=entities_by_key["meridian"].id,
                    memory_id=created_by_key["loc_current"].id,
                    valid_from=now - timedelta(days=14),
                ),
                MemoryEdgeModel(
                    user_id=demo_user.id,
                    subject_id=entities_by_key["user"].id,
                    predicate="VISITED",
                    object_id=entities_by_key["tokyo"].id,
                    memory_id=created_by_key["event_tokyo"].id,
                    valid_from=now - timedelta(days=90),
                    valid_to=now - timedelta(days=76),
                ),
                MemoryEdgeModel(
                    user_id=demo_user.id,
                    subject_id=entities_by_key["user"].id,
                    predicate="RAN_WITH",
                    object_id=entities_by_key["alex"].id,
                    memory_id=created_by_key["event_workout_1"].id,
                    valid_from=now - timedelta(days=9),
                    valid_to=now - timedelta(days=9),
                ),
            ]
        )

        await db.commit()
        print(
            f"[seed_demo] Seeded Demo user (id={demo_user.id}) with "
            f"{len(created_by_key)} memories (1 superseded chain), "
            f"{len(entities_by_key)} entities, 5 graph edges, and 1 conversation."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Coherence v2 Demo user")
    parser.add_argument("--reset", action="store_true", help="Delete and re-seed Demo user")
    parser.add_argument("--fake-embeddings", action="store_true", help="Use deterministic fake vectors (no OpenAI API calls)")
    args = parser.parse_args()

    async def _run():
        try:
            await seed_demo(reset=args.reset, fake_embeddings=args.fake_embeddings)
        finally:
            await close_embedding_client()
            await engine.dispose()

    asyncio.run(_run())


if __name__ == "__main__":
    main()
