"""Event bus and hooks (including Postgres AgentRunRecorder persistence)."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Callable, Protocol
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db_models import AgentRunModel, AgentRunStepModel
from app.harness.types import (
    IntentClassifiedEvent,
    MemoriesRetrievedEvent,
    RunCompletedEvent,
    RunEvent,
    RunStartedEvent,
    StepFinishedEvent,
    StepStartedEvent,
)

logger = logging.getLogger(__name__)


class RunHook(Protocol):
    async def on_event(self, event: RunEvent) -> None: ...


class EventBus:
    """Dispatches typed RunEvents to registered hooks without failing the main turn."""

    def __init__(self, hooks: list[RunHook] | None = None) -> None:
        self._hooks: list[RunHook] = list(hooks or [])

    def add_hook(self, hook: RunHook) -> None:
        self._hooks.append(hook)

    async def emit(self, event: RunEvent) -> None:
        for hook in self._hooks:
            try:
                await hook.on_event(event)
            except Exception as exc:
                logger.warning("Harness hook %s failed on %s: %s", type(hook).__name__, event.event, exc)


class AgentRunRecorder:
    """
    Hook that collects per-step spans and persists a complete trace row
    into `agent_runs` + `agent_run_steps` when the run finishes.
    """

    def __init__(
        self,
        session_factory: Callable[[], AsyncSession],
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
    ) -> None:
        self._session_factory = session_factory
        self._user_id = user_id
        self._conversation_id = conversation_id
        self._mode: str = "pipeline"
        self._intent: str | None = None
        self._retrieval_query: str | None = None
        self._step_starts: dict[tuple[str, int], datetime] = {}
        self._steps: list[dict] = []

    async def on_event(self, event: RunEvent) -> None:
        if isinstance(event, RunStartedEvent):
            self._mode = event.mode
        elif isinstance(event, StepStartedEvent):
            self._step_starts[(event.step_name, event.step_order)] = event.timestamp
        elif isinstance(event, StepFinishedEvent):
            started = self._step_starts.pop(
                (event.step_name, event.step_order),
                event.timestamp,
            )
            self._steps.append(
                {
                    "step_name": event.step_name,
                    "step_order": event.step_order,
                    "started_at": started,
                    "duration_ms": event.duration_ms,
                    "metadata": event.metadata,
                }
            )
        elif isinstance(event, IntentClassifiedEvent):
            self._intent = event.intent
            if event.retrieval_query:
                self._retrieval_query = event.retrieval_query
        elif isinstance(event, MemoriesRetrievedEvent):
            if event.query:
                self._retrieval_query = event.query
        elif isinstance(event, RunCompletedEvent):
            await self._persist(event)

    async def _persist(self, completed: RunCompletedEvent) -> None:
        run_uuid = uuid.UUID(completed.run_id)
        async with self._session_factory() as db:
            run_row = AgentRunModel(
                id=run_uuid,
                user_id=self._user_id,
                conversation_id=self._conversation_id,
                mode=completed.mode,
                intent=completed.intent or self._intent,
                retrieval_query=completed.retrieval_query or self._retrieval_query,
                retry_count=completed.retry_count,
                retrieved_memories=[m.model_dump(mode="json") for m in completed.retrieved_memories],
                total_ms=completed.total_ms,
                ttft_ms=completed.ttft_ms,
                input_tokens=completed.input_tokens,
                output_tokens=completed.output_tokens,
                cost_usd=completed.cost_usd,
                created_at=datetime.now(timezone.utc),
            )
            db.add(run_row)
            await db.flush()

            for step in self._steps:
                db.add(
                    AgentRunStepModel(
                        run_id=run_uuid,
                        step_name=step["step_name"],
                        step_order=step["step_order"],
                        started_at=step["started_at"],
                        duration_ms=step["duration_ms"],
                        step_metadata=step["metadata"],
                    )
                )

            await db.commit()
