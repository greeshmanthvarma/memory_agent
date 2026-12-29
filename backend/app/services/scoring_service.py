"""Ranking weights are independent knobs for retrieval evaluation."""

from datetime import datetime, timezone
import math

from app.db_models import MemoryModel
from app.models import Memory

RELEVANCE_WEIGHT = 0.65
RECENCY_WEIGHT = 0.20
IMPORTANCE_WEIGHT = 0.15
DECAY_DAYS = 30.0
DURABLE_FLOOR = 0.80


def compute_composite_score(
    memory: MemoryModel | Memory, relevance_score: float, now: datetime | None = None,
) -> float:
    """Exponential forgetting with diminishing reinforcement per retrieval."""
    last_seen = memory.last_accessed_at or memory.created_at
    now = now or datetime.now(timezone.utc)
    age_days = max(0.0, (now - last_seen).total_seconds() / 86400)
    stability = DECAY_DAYS * (1 + math.log1p(max(0, memory.access_count)))
    recency = math.exp(-age_days / stability)
    if memory.memory_type == "explicit" or memory.kind in ("core", "procedural"):
        recency = DURABLE_FLOOR + (1 - DURABLE_FLOOR) * recency

    return (
        RELEVANCE_WEIGHT * min(1.0, max(0.0, relevance_score))
        + RECENCY_WEIGHT * recency
        + IMPORTANCE_WEIGHT * min(1.0, max(0.0, memory.importance_score / 10.0))
    )
