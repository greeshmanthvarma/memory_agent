from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from typing import Any, AsyncIterator
import uuid

from fastapi import FastAPI
import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.db_models import (
    AgentRunModel,
    AgentRunStepModel,
    ConversationCompactionModel,
    ConversationModel,
    MessageModel,
    MessageRole,
    UserModel,
)
from app.harness.context import load_and_manage_context
from app.harness.runner import HarnessRunner, _summarize_retrieved
from app.harness.tools import MemoryToolRegistry, translate_query_filters
from app.harness.types import (
    CompactionTriggeredEvent,
    IntentClassifiedEvent,
    MemoriesRetrievedEvent,
    ProviderTurnResult,
    QueryAnalysisOutput,
    RetryTriggeredEvent,
    RunCompletedEvent,
    RunConfig,
    StepFinishedEvent,
    StructuredQueryFilters,
    TokenDeltaEvent,
    ToolCall,
    ToolCalledEvent,
    ToolResultEvent,
    UsageStats,
)
from app.middleware.auth import get_current_user
from app.models import MemoryCreate, MemoryUpdate
from app.routers.chatRoutes import chat_router
from app.services.memory_service import create_memory, update_memory
from app.utils.ids import uuid7
from tests.conftest import make_unit_vector


class FakeProvider:
    """Deterministic test double implementing LLMProvider."""

    model = "fake-gpt"

    def __init__(
        self,
        *,
        qa_responses: list[QueryAnalysisOutput] | None = None,
        stream_chunks: list[str] | None = None,
        tool_turns: list[ProviderTurnResult] | None = None,
        compaction_summary: str = "- User discussed coffee and SF move.",
        cancel_after_chunks: int | None = None,
    ) -> None:
        self._qa_responses = list(qa_responses or [])
        self._stream_chunks = list(stream_chunks or ["Hello ", "from ", "harness!"])
        self._tool_turns = list(tool_turns or [])
        self._compaction_summary = compaction_summary
        self._cancel_after_chunks = cancel_after_chunks
        self.qa_calls = 0
        self.stream_calls = 0
        self.compaction_calls = 0

    async def parse_structured(self, *, instructions, user_input, response_model):
        idx = min(self.qa_calls, len(self._qa_responses) - 1)
        self.qa_calls += 1
        return self._qa_responses[idx], UsageStats(input_tokens=50, output_tokens=20, cost_usd=0.0001)

    async def stream_text(self, *, instructions, messages, usage_out=None) -> AsyncIterator[str]:
        self.stream_calls += 1
        for i, chunk in enumerate(self._stream_chunks):
            if self._cancel_after_chunks is not None and i >= self._cancel_after_chunks:
                raise asyncio.CancelledError()
            yield chunk
        if usage_out is not None:
            usage_out.add(UsageStats(input_tokens=120, output_tokens=40, cost_usd=0.0002))

    async def create_tool_turn(self, *, instructions, input_items, tools) -> ProviderTurnResult:
        if self._tool_turns:
            return self._tool_turns.pop(0)
        return ProviderTurnResult(text="Done.", usage=UsageStats(input_tokens=80, output_tokens=15, cost_usd=0.0001))

    async def generate_text(self, *, instructions, user_input):
        return "Generated", UsageStats(input_tokens=20, output_tokens=5, cost_usd=0.00002)

    async def summarize_for_compaction(self, messages, prior_summary=None):
        self.compaction_calls += 1
        return self._compaction_summary, UsageStats(input_tokens=200, output_tokens=30, cost_usd=0.0001)

    async def close(self) -> None:
        pass


def _make_fake_memory(content: str, category: str = "fact"):
    return SimpleNamespace(
        id=uuid7(),
        content=content,
        memory_type="implicit",
        memory_category=category,
        kind="semantic",
        tags=["test"],
        created_at=datetime.now(timezone.utc),
        valid_to=None,
    )


def _noop_session_factory():
    """Minimal fake async session factory for pure unit tests (no Postgres needed)."""

    class _FakeExecResult:
        def scalar_one_or_none(self):
            return None

        def scalars(self):
            return self

        def all(self):
            return []

    class _FakeSession:
        async def execute(self, *args, **kwargs):
            return _FakeExecResult()

    @asynccontextmanager
    async def _ctx():
        yield _FakeSession()

    return _ctx


# ---------------------------------------------------------------------------
# Unit tests: Filter translation, SSE encoding, Pipeline & Agentic modes
# ---------------------------------------------------------------------------


def test_translate_query_filters_maps_time_ranges_and_fields():
    ref = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    assert translate_query_filters({}, now=ref) is None
    assert translate_query_filters(StructuredQueryFilters(), now=ref) is None

    sf = translate_query_filters(
        StructuredQueryFilters(
            time_range="last_week",
            memory_category="event",
            tags=["fitness"],
        ),
        now=ref,
    )
    assert sf is not None
    assert sf.valid_after == ref - timedelta(days=7)
    assert sf.memory_category == "event"
    assert sf.tags == ["fitness"]


async def test_pipeline_general_knowledge_skips_retrieval_and_formats_sse():
    provider = FakeProvider(
        qa_responses=[QueryAnalysisOutput(intent="general_knowledge", retrieval_query=None)],
        stream_chunks=["TCP ", "is reliable."],
    )
    retrieve_called = False

    async def fake_retrieve(**kwargs):
        nonlocal retrieve_called
        retrieve_called = True
        return []

    runner = HarnessRunner(
        provider=provider,
        session_factory=_noop_session_factory(),
        embed_fn=lambda q: asyncio.sleep(0, result=[0.0] * 1536),
        retrieve_fn=fake_retrieve,
        record_trace=False,
    )
    cfg = RunConfig(user_id=uuid7(), conversation_id=uuid7(), user_message="How does TCP work?", mode="pipeline")
    state_out: dict[str, Any] = {}
    events = [ev async for ev in runner.run(cfg, state_out=state_out)]

    assert retrieve_called is False
    assert state_out["turn_state"].assistant_response == "TCP is reliable."
    assert any(isinstance(e, IntentClassifiedEvent) and e.intent == "general_knowledge" for e in events)
    assert not any(isinstance(e, MemoriesRetrievedEvent) for e in events)

    completed = [e for e in events if isinstance(e, RunCompletedEvent)][0]
    assert completed.ttft_ms is not None and completed.ttft_ms >= 0
    assert completed.input_tokens == 170
    assert completed.output_tokens == 60

    sse_frame = completed.to_sse()
    assert sse_frame.startswith("event: run_completed\ndata: ")
    payload = json.loads(sse_frame.split("data: ", 1)[1].strip())
    assert payload["mode"] == "pipeline"


async def test_pipeline_executes_filters_and_relaxes_if_empty():
    mem = _make_fake_memory("User completed a trail run", category="event")
    provider = FakeProvider(
        qa_responses=[
            QueryAnalysisOutput(
                intent="personal",
                retrieval_query="recent trail runs",
                filters=StructuredQueryFilters(time_range="today", memory_category="event"),
            )
        ],
    )
    seen_filters = []

    async def fake_retrieve(**kwargs):
        seen_filters.append(kwargs.get("filters"))
        # Strict filter returns empty; relaxed unfiltered returns match
        if kwargs.get("filters") is not None:
            return []
        return [{"memory": mem, "similarity": 0.88, "rrf_score": 0.03}]

    runner = HarnessRunner(
        provider=provider,
        session_factory=_noop_session_factory(),
        embed_fn=lambda q: asyncio.sleep(0, result=[0.0] * 1536),
        retrieve_fn=fake_retrieve,
        record_trace=False,
    )
    cfg = RunConfig(user_id=uuid7(), conversation_id=uuid7(), user_message="recent trail runs", mode="pipeline")
    events = [ev async for ev in runner.run(cfg)]

    assert len(seen_filters) == 2
    assert seen_filters[0] is not None and seen_filters[0].memory_category == "event"
    assert seen_filters[1] is None
    retrieved_events = [e for e in events if isinstance(e, MemoriesRetrievedEvent)]
    assert retrieved_events[0].count == 1


async def test_pipeline_retries_on_low_score_and_caps_at_max_retries():
    provider = FakeProvider(
        qa_responses=[
            QueryAnalysisOutput(intent="personal", retrieval_query="same query"),
            # Model repeats same query on retry -> harness forces user_message fallback
            QueryAnalysisOutput(intent="personal", retrieval_query="same query"),
            QueryAnalysisOutput(intent="personal", retrieval_query="broader query"),
        ],
    )
    low_mem = _make_fake_memory("Weak match")

    async def fake_retrieve(**kwargs):
        return [{"memory": low_mem, "similarity": 0.005, "rrf_score": 0.01}]

    runner = HarnessRunner(
        provider=provider,
        session_factory=_noop_session_factory(),
        embed_fn=lambda q: asyncio.sleep(0, result=[0.0] * 1536),
        retrieve_fn=fake_retrieve,
        record_trace=False,
    )
    cfg = RunConfig(
        user_id=uuid7(),
        conversation_id=uuid7(),
        user_message="where do I live?",
        mode="pipeline",
        max_retrieval_retries=2,
        min_rerank_score=0.03,
    )
    events = [ev async for ev in runner.run(cfg)]

    retries = [e for e in events if isinstance(e, RetryTriggeredEvent)]
    assert len(retries) == 2
    assert provider.qa_calls == 3
    intents = [e for e in events if isinstance(e, IntentClassifiedEvent)]
    # Attempt 1 forced fallback to user_message because model repeated "same query"
    assert intents[1].retrieval_query == "where do I live?"

    # Step spans carry enough detail to rebuild the X-Ray after a page refresh
    evaluations = [e for e in events if isinstance(e, StepFinishedEvent) and e.step_name == "retrieval_evaluation"]
    assert [bool(e.metadata["reason"]) for e in evaluations] == [True, True, False]
    analyses = [e for e in events if isinstance(e, StepFinishedEvent) and e.step_name == "query_analysis"]
    assert analyses[1].metadata["retrieval_query"] == "where do I live?"


async def test_pipeline_respects_cancellation_cleanly():
    provider = FakeProvider(
        qa_responses=[QueryAnalysisOutput(intent="general_knowledge", retrieval_query=None)],
        stream_chunks=["Part 1 ", "Part 2 ", "Part 3"],
        cancel_after_chunks=1,
    )
    runner = HarnessRunner(
        provider=provider,
        session_factory=_noop_session_factory(),
        record_trace=False,
    )
    cfg = RunConfig(user_id=uuid7(), conversation_id=uuid7(), user_message="Hi", mode="pipeline")

    collected_tokens = []
    with pytest.raises(asyncio.CancelledError):
        async for ev in runner.run(cfg):
            if isinstance(ev, TokenDeltaEvent):
                collected_tokens.append(ev.delta)
    assert collected_tokens == ["Part 1 "]


async def test_agentic_mode_runs_parallel_tool_calls_and_responds():
    mem_loc = _make_fake_memory("Lives in San Francisco")
    mem_food = _make_fake_memory("Vegetarian who loves ramen")

    provider = FakeProvider(
        tool_turns=[
            ProviderTurnResult(
                tool_calls=[
                    ToolCall(call_id="c1", name="search_memories", arguments={"query": "user location"}),
                    ToolCall(call_id="c2", name="search_memories", arguments={"query": "diet food", "memory_category": "preference"}),
                ],
                raw_output_items=[
                    {"type": "function_call", "call_id": "c1", "name": "search_memories", "arguments": '{"query": "user location"}'},
                    {"type": "function_call", "call_id": "c2", "name": "search_memories", "arguments": '{"query": "diet food"}'},
                ],
                usage=UsageStats(input_tokens=100, output_tokens=30, cost_usd=0.0001),
            ),
            ProviderTurnResult(
                text="Try Marufuku Ramen in San Francisco—great vegetarian options!",
                tool_calls=[],
                usage=UsageStats(input_tokens=200, output_tokens=25, cost_usd=0.00015),
            ),
        ]
    )

    async def fake_retrieve(**kwargs):
        q = kwargs["query"]
        if "location" in q:
            return [{"memory": mem_loc, "similarity": 0.92, "rrf_score": 0.03}]
        return [{"memory": mem_food, "similarity": 0.89, "rrf_score": 0.025}]

    runner = HarnessRunner(
        provider=provider,
        session_factory=_noop_session_factory(),
        embed_fn=lambda q: asyncio.sleep(0, result=[0.0] * 1536),
        retrieve_fn=fake_retrieve,
        record_trace=False,
    )
    cfg = RunConfig(user_id=uuid7(), conversation_id=uuid7(), user_message="Good dinner near me?", mode="agentic")
    state_out: dict[str, Any] = {}
    events = [ev async for ev in runner.run(cfg, state_out=state_out)]

    tool_called = [e for e in events if isinstance(e, ToolCalledEvent)]
    tool_results = [e for e in events if isinstance(e, ToolResultEvent)]
    assert len(tool_called) == 2
    assert len(tool_results) == 2
    assert len(state_out["turn_state"].retrieval_results) == 2
    assert "Marufuku" in state_out["turn_state"].assistant_response

    first_step = [e for e in events if isinstance(e, StepFinishedEvent) and e.step_name == "agentic_step"][0]
    assert [t["arguments"]["query"] for t in first_step.metadata["tools"]] == ["user location", "diet food"]
    assert all(t["result_count"] == 1 for t in first_step.metadata["tools"])


def test_retrieved_summary_preserves_graph_provenance():
    direct, neighbor = _make_fake_memory("Lives in San Francisco"), _make_fake_memory("Works at Meridian Labs")
    summaries = _summarize_retrieved(
        [
            {"memory": direct, "similarity": 0.9, "composite_score": 0.8},
            {"memory": neighbor, "similarity": 0.0, "composite_score": 0.52, "via_graph": True},
        ]
    )
    assert [(m.via_graph, m.composite_score) for m in summaries] == [(False, 0.8), (True, 0.52)]

    # Direct matches filling the cap must not hide the graph neighbors
    crowded = [{"memory": _make_fake_memory(f"Match {i}"), "similarity": 0.9} for i in range(12)]
    summaries = _summarize_retrieved([*crowded, {"memory": neighbor, "similarity": 0.0, "via_graph": True}])
    assert len(summaries) == 10
    assert summaries[-1].via_graph is True


# ---------------------------------------------------------------------------
# Real Postgres 16 + pgvector integration tests (run when TEST_DATABASE_URL set)
# ---------------------------------------------------------------------------


async def test_harness_persists_agent_run_and_steps_and_compacts_context(db_session, test_user):
    conv = ConversationModel(user_id=test_user.id, title="Long chat")
    db_session.add(conv)
    await db_session.commit()
    await db_session.refresh(conv)

    # Insert 10 verbose messages so token budget triggers compaction
    base_time = datetime.now(timezone.utc) - timedelta(minutes=20)
    for i in range(10):
        db_session.add(
            MessageModel(
                conversation_id=conv.id,
                role=MessageRole.USER if i % 2 == 0 else MessageRole.ASSISTANT,
                content=f"Turn {i}: " + ("detailed context about San Francisco and coffee " * 12),
                created_at=base_time + timedelta(seconds=i * 10),
            )
        )
    await db_session.commit()

    provider = FakeProvider(
        qa_responses=[QueryAnalysisOutput(intent="general_knowledge", retrieval_query=None)],
        stream_chunks=["Compacted ", "reply!"],
        compaction_summary="- User talked extensively about San Francisco and specialty coffee.",
    )

    @asynccontextmanager
    async def shared_session():
        yield db_session

    runner = HarnessRunner(
        provider=provider,
        session_factory=shared_session,
        record_trace=True,
    )
    cfg = RunConfig(
        user_id=test_user.id,
        conversation_id=conv.id,
        user_message="Thanks!",
        mode="pipeline",
        max_context_tokens=200,  # Low budget to force compaction
        keep_recent_messages=4,
    )
    events = [ev async for ev in runner.run(cfg)]

    compactions = [e for e in events if isinstance(e, CompactionTriggeredEvent)]
    assert len(compactions) == 1
    assert compactions[0].messages_compacted == 6
    assert compactions[0].tokens_after < compactions[0].tokens_before
    assert provider.compaction_calls == 1

    # Verify compaction row persisted in Postgres
    comp_rows = (
        await db_session.execute(
            select(ConversationCompactionModel).where(ConversationCompactionModel.conversation_id == conv.id)
        )
    ).scalars().all()
    assert len(comp_rows) == 1

    # Subsequent load uses the compaction summary without re-compacting
    second_load = await load_and_manage_context(
        conversation_id=conv.id,
        db=db_session,
        provider=provider,
        max_context_tokens=5000,
        keep_recent_messages=4,
    )
    assert second_load.compaction_performed is False
    assert second_load.compacted_summary == "- User talked extensively about San Francisco and specialty coffee."
    assert len(second_load.messages) == 4

    # Verify AgentRunRecorder persisted agent_runs + agent_run_steps
    run_row = (
        await db_session.execute(
            select(AgentRunModel)
            .options(selectinload(AgentRunModel.steps))
            .where(AgentRunModel.id == cfg.run_id)
        )
    ).scalar_one()
    assert run_row.mode == "pipeline"
    assert run_row.intent == "general_knowledge"
    assert run_row.total_ms is not None and run_row.total_ms >= 0
    step_names = [s.step_name for s in sorted(run_row.steps, key=lambda s: s.step_order)]
    assert step_names == ["load_context", "query_analysis", "respond"]


async def test_memory_tool_registry_get_memory_history_in_postgres(db_session, test_user):
    vec = make_unit_vector(50)
    m_old = (
        await create_memory(
            MemoryCreate(content="Lived in Austin", memory_type="implicit", memory_category="fact"),
            vec,
            test_user.id,
            db_session,
            bypass_similarity_check=True,
        )
    )["memory"]
    m_new = (
        await create_memory(
            MemoryCreate(content="Moved to San Francisco", memory_type="implicit", memory_category="fact"),
            vec,
            test_user.id,
            db_session,
            bypass_similarity_check=True,
        )
    )["memory"]
    await update_memory(m_old.id, MemoryUpdate(superseded_by_id=m_new.id), None, test_user.id, db_session)

    @asynccontextmanager
    async def shared_session():
        yield db_session

    registry = MemoryToolRegistry(user_id=test_user.id, session_factory=shared_session)
    text_out, versions = await registry.execute("get_memory_history", {"memory_id": str(m_new.id)})
    assert "Lived in Austin" in text_out
    assert "Moved to San Francisco" in text_out
    assert len(versions) == 2


async def test_runs_endpoint_lists_recent_runs_and_summarizes_all(db_session, test_user):
    other_user = UserModel(id=uuid7(), email=f"{uuid7().hex}@coherence.test", username=uuid7().hex)
    db_session.add(other_user)
    await db_session.commit()

    now = datetime.now(timezone.utc)

    def make_run(user_id, minutes_ago: int, **fields) -> AgentRunModel:
        return AgentRunModel(user_id=user_id, created_at=now - timedelta(minutes=minutes_ago), **fields)

    def usage(tokens_in: int, tokens_out: int, cost: float) -> dict[str, Any]:
        return {"input_tokens": tokens_in, "output_tokens": tokens_out, "cost_usd": cost}

    newest = make_run(
        test_user.id, 1, mode="agentic", intent="personal", total_ms=4000, ttft_ms=3000, **usage(400, 40, 0.004)
    )
    newest.steps = [
        AgentRunStepModel(step_name="respond", step_order=2, started_at=now, duration_ms=10),
        AgentRunStepModel(step_name="load_context", step_order=1, started_at=now, duration_ms=5),
    ]
    db_session.add_all(
        [
            newest,
            make_run(test_user.id, 2, mode="pipeline", intent="personal", total_ms=1000, ttft_ms=500,
                     retry_count=2, **usage(100, 10, 0.001)),
            make_run(test_user.id, 3, mode="pipeline", intent="general_knowledge", total_ms=3000, ttft_ms=700,
                     **usage(200, 20, 0.002)),
            # Token usage and latency are nullable and must not break aggregation
            make_run(test_user.id, 4, mode="pipeline", intent=None),
            make_run(other_user.id, 0, mode="pipeline", intent="personal", total_ms=99_999, **usage(9, 9, 9.0)),
        ]
    )
    await db_session.commit()

    app = FastAPI()
    app.include_router(chat_router)
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: test_user
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/chat/runs", params={"limit": 2})
            assert (await client.get("/api/chat/runs", params={"limit": 201})).status_code == 422
            detail = await client.get(f"/api/chat/runs/{newest.id}")
            app.dependency_overrides[get_current_user] = lambda: UserModel(id=uuid7())
            empty = await client.get("/api/chat/runs")
    finally:
        await db_session.delete(other_user)
        await db_session.commit()

    assert response.status_code == 200
    body = response.json()
    assert [run["mode"] for run in body["runs"]] == ["agentic", "pipeline"]
    assert [step["step_name"] for step in body["runs"][0]["steps"]] == ["load_context", "respond"]
    assert detail.status_code == 200 and detail.json()["id"] == str(newest.id)

    # The summary spans all four runs even though only two were listed
    summary = body["summary"]
    assert summary["total_runs"] == 4
    assert summary["avg_total_ms"] == pytest.approx(2666.67)
    assert summary["p50_total_ms"] == 3000
    assert summary["p95_total_ms"] == 3900
    assert summary["p50_ttft_ms"] == 700
    assert summary["retry_rate"] == 0.25
    assert (summary["total_input_tokens"], summary["total_output_tokens"]) == (700, 70)
    assert summary["total_cost_usd"] == pytest.approx(0.007)
    assert summary["by_intent"] == {"personal": 2, "general_knowledge": 1, "unclassified": 1}
    assert summary["by_mode"]["pipeline"]["total_runs"] == 3
    assert summary["by_mode"]["pipeline"]["p50_total_ms"] == 2000
    assert summary["by_mode"]["agentic"]["retry_rate"] == 0

    assert empty.json()["runs"] == []
    assert empty.json()["summary"]["total_runs"] == 0
    assert empty.json()["summary"]["p50_total_ms"] is None
    assert set(empty.json()["summary"]["by_mode"]) == {"pipeline", "agentic"}
