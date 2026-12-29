"""Aggregate latency, retry, token, and cost metrics over a user's agent runs."""

import uuid

from sqlalchemy import case, func, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession

from app.db_models import AgentRunModel
from app.models import RunMetrics, RunSummary

RUN_MODES = ("pipeline", "agentic")


def _metric_columns() -> list:
    run = AgentRunModel
    return [
        func.count().label("total_runs"),
        func.avg(run.total_ms).label("avg_total_ms"),
        func.percentile_cont(0.5).within_group(run.total_ms).label("p50_total_ms"),
        func.percentile_cont(0.95).within_group(run.total_ms).label("p95_total_ms"),
        func.percentile_cont(0.5).within_group(run.ttft_ms).label("p50_ttft_ms"),
        func.avg(case((run.retry_count > 0, 1.0), else_=0.0)).label("retry_rate"),
        func.coalesce(func.sum(run.input_tokens), 0).label("total_input_tokens"),
        func.coalesce(func.sum(run.output_tokens), 0).label("total_output_tokens"),
        func.coalesce(func.sum(run.cost_usd), 0.0).label("total_cost_usd"),
    ]


def _to_metrics(row: RowMapping) -> dict:
    def rounded(key: str, digits: int) -> float | None:
        return round(float(row[key]), digits) if row[key] is not None else None

    return {
        "total_runs": row["total_runs"],
        "avg_total_ms": rounded("avg_total_ms", 2),
        "p50_total_ms": rounded("p50_total_ms", 2),
        "p95_total_ms": rounded("p95_total_ms", 2),
        "p50_ttft_ms": rounded("p50_ttft_ms", 2),
        "retry_rate": rounded("retry_rate", 4) or 0.0,
        "total_input_tokens": row["total_input_tokens"],
        "total_output_tokens": row["total_output_tokens"],
        "total_cost_usd": rounded("total_cost_usd", 6) or 0.0,
    }


async def summarize_agent_runs(user_id: uuid.UUID, db: AsyncSession) -> RunSummary:
    """Summarize every run the user has recorded, overall and split by mode and intent."""
    owned = AgentRunModel.user_id == user_id
    overall = (await db.execute(select(*_metric_columns()).where(owned))).mappings().one()
    by_mode = (
        await db.execute(
            select(AgentRunModel.mode, *_metric_columns()).where(owned).group_by(AgentRunModel.mode)
        )
    ).mappings()
    intent = func.coalesce(AgentRunModel.intent, "unclassified")
    by_intent = await db.execute(select(intent, func.count()).where(owned).group_by(intent))

    modes = {mode: RunMetrics() for mode in RUN_MODES}
    modes.update({row["mode"]: RunMetrics(**_to_metrics(row)) for row in by_mode})
    return RunSummary(
        **_to_metrics(overall),
        by_mode=modes,
        by_intent={name: count for name, count in by_intent},
    )
