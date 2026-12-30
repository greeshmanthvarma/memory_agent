"""
Custom Async Agent Harness Runner.

Supports two composable execution modes over the same Postgres pgvector + BM25/FTS stack:
- `pipeline`: deterministic `load_context -> query_analysis -> hybrid retrieve (+filters) -> evaluate/retry -> stream respond`
- `agentic`:  `load_context -> bounded tool-calling loop (search_memories, get_memory_history) -> stream respond`

Every step emits typed `RunEvent` objects that simultaneously feed SSE X-Ray streaming
and the `AgentRunRecorder` hook (`agent_runs` + `agent_run_steps`).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, AsyncIterator, Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.harness.context import load_and_manage_context
from app.harness.events import AgentRunRecorder, EventBus, RunHook
from app.harness.prompts import (
    AGENTIC_SYSTEM_PROMPT,
    NO_RETRY_CONTEXT,
    QUERY_ANALYSIS_SYSTEM_PROMPT,
    RESPONSE_SYSTEM_PROMPT,
    RETRY_CONTEXT_TEMPLATE,
    format_retrieval_results_for_prompt,
    select_context_results,
)
from app.harness.provider import LLMProvider, get_default_provider
from app.harness.tools import MemoryToolRegistry, translate_query_filters
from app.harness.types import (
    CompactionTriggeredEvent,
    IntentClassifiedEvent,
    MemoriesRetrievedEvent,
    QueryAnalysisOutput,
    RetrievedMemorySummary,
    RetryTriggeredEvent,
    RunCompletedEvent,
    RunConfig,
    RunErrorEvent,
    RunEvent,
    RunStartedEvent,
    StepFinishedEvent,
    StepStartedEvent,
    StructuredQueryFilters,
    TokenDeltaEvent,
    ToolCalledEvent,
    ToolResultEvent,
    TurnState,
    UsageStats,
)
from app.services.embedding_service import embed_text
from app.services.search_service import SearchFilters

logger = logging.getLogger(__name__)

EmbedFn = Callable[[str], Awaitable[list[float]]]
RetrieveFn = Callable[..., Awaitable[list[dict[str, Any]]]]


def _normalize_query(q: str | None) -> str:
    return " ".join(str(q or "").lower().split())


def _summarize_retrieved(results: list[dict[str, Any]], max_items: int = 10) -> list[RetrievedMemorySummary]:
    summaries: list[RetrievedMemorySummary] = []
    # Same selection the prompt uses, so graph neighbors the model saw stay visible in the trace.
    for item in select_context_results(results, max_items):
        mem = item.get("memory")
        if mem is None:
            continue
        summaries.append(
            RetrievedMemorySummary(
                id=str(getattr(mem, "id", "")),
                content=str(getattr(mem, "content", "")),
                similarity=float(item.get("similarity", 0.0) or 0.0),
                rrf_score=float(item.get("rrf_score", 0.0) or 0.0),
                composite_score=item.get("composite_score"),
                via_graph=bool(item.get("via_graph", False)),
                memory_type=str(getattr(mem, "memory_type", "implicit")),
                memory_category=getattr(mem, "memory_category", None),
                tags=list(getattr(mem, "tags", []) or []),
            )
        )
    return summaries


def _merge_retrieval_results(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = {r["memory"].id: r for r in existing if r.get("memory") is not None}
    for r in incoming:
        mem = r.get("memory")
        if mem is None:
            continue
        mid = mem.id
        if mid not in seen or (not r.get("via_graph") and seen[mid].get("via_graph")) or (
            float(r.get("similarity", 0.0)) > float(seen[mid].get("similarity", 0.0))
        ):
            seen[mid] = r
    return sorted(seen.values(), key=lambda x: float(x.get("composite_score", x.get("similarity", 0.0))), reverse=True)


class HarnessRunner:
    """Async agent runner with injectable provider, retriever, DB session factory, and hooks."""

    def __init__(
        self,
        *,
        provider: LLMProvider | None = None,
        session_factory: Callable[[], AsyncSession] = AsyncSessionLocal,
        embed_fn: EmbedFn = embed_text,
        retrieve_fn: RetrieveFn | None = None,
        hooks: list[RunHook] | None = None,
        record_trace: bool = True,
    ) -> None:
        self._provider = provider or get_default_provider()
        self._session_factory = session_factory
        self._embed_fn = embed_fn
        if retrieve_fn is None:
            from app.services.memory_service import get_memory_by_query

            retrieve_fn = get_memory_by_query
        self._retrieve_fn = retrieve_fn
        self._extra_hooks = list(hooks or [])
        self._record_trace = record_trace

    def _build_bus(self, config: RunConfig) -> EventBus:
        hooks: list[RunHook] = list(self._extra_hooks)
        if self._record_trace:
            hooks.append(
                AgentRunRecorder(
                    session_factory=self._session_factory,
                    user_id=config.user_id,
                    conversation_id=config.conversation_id,
                )
            )
        return EventBus(hooks)

    async def _emit(self, bus: EventBus, event: RunEvent) -> RunEvent:
        await bus.emit(event)
        return event

    async def _single_retrieval(
        self,
        query_text: str,
        user_id,
        filters: SearchFilters | None,
    ) -> list[dict[str, Any]]:
        dense = await self._embed_fn(query_text)
        async with self._session_factory() as db:
            return await self._retrieve_fn(
                query=query_text,
                dense_query_vector=dense,
                user_id=user_id,
                db=db,
                filters=filters,
            )

    def _ensure_user_message_in_history(self, state: TurnState) -> list[dict[str, str]]:
        messages = list(state.conversation_messages)
        if not messages or messages[-1].get("role") != "user" or messages[-1].get("content") != state.config.user_message:
            messages.append({"role": "user", "content": state.config.user_message})
        return messages

    def _compaction_block(self, state: TurnState) -> str:
        if not state.compacted_summary:
            return ""
        return f"\nSummary of earlier turns in this conversation:\n{state.compacted_summary}\n"

    async def run(
        self,
        config: RunConfig,
        state_out: dict[str, Any] | None = None,
    ) -> AsyncIterator[RunEvent]:
        """Execute one assistant turn and yield typed RunEvents."""
        run_id_str = str(config.run_id)
        bus = self._build_bus(config)
        state = TurnState(config=config)
        if state_out is not None:
            state_out["turn_state"] = state

        run_t0 = time.perf_counter()
        yield await self._emit(
            bus,
            RunStartedEvent(
                run_id=run_id_str,
                mode=config.mode,
                conversation_id=str(config.conversation_id),
            ),
        )

        try:
            # 1. Load context & auto-compact if over token budget
            async for ev in self._step_load_context(state, bus, run_id_str):
                yield ev

            # 2. Execute selected mode
            if config.mode == "agentic":
                async for ev in self._run_agentic_mode(state, bus, run_id_str, run_t0):
                    yield ev
            else:
                async for ev in self._run_pipeline_mode(state, bus, run_id_str, run_t0):
                    yield ev

            # 3. Emit completion summary (triggers AgentRunRecorder persistence)
            total_ms = (time.perf_counter() - run_t0) * 1000.0
            yield await self._emit(
                bus,
                RunCompletedEvent(
                    run_id=run_id_str,
                    mode=config.mode,
                    intent=state.intent,
                    retrieval_query=state.retrieval_query,
                    retry_count=state.retry_count,
                    total_ms=round(total_ms, 2),
                    ttft_ms=round(state.ttft_ms, 2) if state.ttft_ms is not None else None,
                    input_tokens=state.usage.input_tokens,
                    output_tokens=state.usage.output_tokens,
                    cost_usd=round(state.usage.cost_usd, 6),
                    retrieved_memories=_summarize_retrieved(state.retrieval_results),
                ),
            )
        except asyncio.CancelledError:
            logger.info("Harness run %s cancelled by caller/client disconnect", run_id_str)
            raise
        except Exception as exc:
            logger.exception("Harness run %s failed: %s", run_id_str, exc)
            yield await self._emit(bus, RunErrorEvent(run_id=run_id_str, error=str(exc)))
            raise

    # ------------------------------------------------------------------
    # Step 1: Context loading & compaction
    # ------------------------------------------------------------------

    async def _step_load_context(
        self,
        state: TurnState,
        bus: EventBus,
        run_id_str: str,
    ) -> AsyncIterator[RunEvent]:
        state.step_counter += 1
        step_order = state.step_counter
        t0 = time.perf_counter()
        yield await self._emit(
            bus,
            StepStartedEvent(run_id=run_id_str, step_name="load_context", step_order=step_order),
        )

        async with self._session_factory() as db:
            loaded = await load_and_manage_context(
                conversation_id=state.config.conversation_id,
                db=db,
                provider=self._provider,
                max_context_tokens=state.config.max_context_tokens,
                keep_recent_messages=state.config.keep_recent_messages,
            )

            try:
                from app.services.memory_file_service import compile_working_memory_index

                working_md = await compile_working_memory_index(state.config.user_id, db)
                if working_md:
                    state.profile_block = (
                        "Core user profile & preferences (compiled working memory — MEMORY.md):\n"
                        + working_md
                    )
            except Exception:
                logger.warning("Unable to compile working memory index", exc_info=True)

        state.conversation_messages = loaded.messages
        state.compacted_summary = loaded.compacted_summary
        state.usage.add(loaded.usage)

        if loaded.compaction_performed:
            yield await self._emit(
                bus,
                CompactionTriggeredEvent(
                    run_id=run_id_str,
                    messages_compacted=loaded.messages_compacted,
                    tokens_before=loaded.tokens_before,
                    tokens_after=loaded.tokens_after,
                ),
            )

        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        yield await self._emit(
            bus,
            StepFinishedEvent(
                run_id=run_id_str,
                step_name="load_context",
                step_order=step_order,
                duration_ms=duration_ms,
                metadata={
                    "messages_loaded": len(loaded.messages),
                    "compacted": loaded.compaction_performed,
                    "tokens_after": loaded.tokens_after,
                },
            ),
        )

    # ------------------------------------------------------------------
    # Mode A: Deterministic Pipeline (analyze -> retrieve/retry -> stream)
    # ------------------------------------------------------------------

    async def _run_pipeline_mode(
        self,
        state: TurnState,
        bus: EventBus,
        run_id_str: str,
        run_t0: float,
    ) -> AsyncIterator[RunEvent]:
        max_attempts = 1 + max(0, state.config.max_retrieval_retries)

        for attempt in range(max_attempts):
            # Step A1: Query Analysis
            state.step_counter += 1
            qa_order = state.step_counter
            qa_t0 = time.perf_counter()
            yield await self._emit(
                bus,
                StepStartedEvent(run_id=run_id_str, step_name="query_analysis", step_order=qa_order),
            )

            retry_context = (
                RETRY_CONTEXT_TEMPLATE.format(
                    retry_count=state.retry_count,
                    max_retries=state.config.max_retrieval_retries,
                    previous_query=state.retrieval_query or "",
                    retry_feedback=state.retry_feedback or "",
                )
                if state.retry_count > 0
                else NO_RETRY_CONTEXT
            )
            qa_prompt = QUERY_ANALYSIS_SYSTEM_PROMPT.format(retry_context=retry_context)

            prev_query = state.retrieval_query
            try:
                qa_out, qa_usage = await asyncio.wait_for(
                    self._provider.parse_structured(
                        instructions=qa_prompt,
                        user_input=state.config.user_message,
                        response_model=QueryAnalysisOutput,
                    ),
                    timeout=state.config.step_timeout_seconds,
                )
                state.usage.add(qa_usage)
            except Exception as exc:
                logger.warning("query_analysis failed (%s); falling back to ambiguous", exc)
                qa_out = QueryAnalysisOutput(
                    intent="ambiguous",
                    retrieval_query=state.config.user_message,
                    filters=StructuredQueryFilters(),
                )

            # Force a distinct query on retry if model repeated the exact same query
            new_query = qa_out.retrieval_query
            if state.retry_count >= 1 and new_query and prev_query:
                if _normalize_query(new_query) == _normalize_query(prev_query):
                    new_query = state.config.user_message.strip() or new_query

            state.intent = qa_out.intent
            state.retrieval_query = new_query
            state.filters = qa_out.filters

            qa_ms = round((time.perf_counter() - qa_t0) * 1000.0, 2)
            yield await self._emit(
                bus,
                IntentClassifiedEvent(
                    run_id=run_id_str,
                    intent=state.intent,
                    retrieval_query=state.retrieval_query,
                    filters=state.filters.model_dump(exclude_none=True),
                    attempt=attempt,
                ),
            )
            yield await self._emit(
                bus,
                StepFinishedEvent(
                    run_id=run_id_str,
                    step_name="query_analysis",
                    step_order=qa_order,
                    duration_ms=qa_ms,
                    metadata={
                        "intent": state.intent,
                        "attempt": attempt,
                        "retrieval_query": state.retrieval_query,
                        "filters": state.filters.model_dump(exclude_defaults=True),
                    },
                ),
            )

            # Skip retrieval for pure general knowledge
            if state.intent == "general_knowledge":
                break

            # Step A2: Parallel Dual-Query Hybrid Retrieval (with active filters!)
            state.step_counter += 1
            ret_order = state.step_counter
            ret_t0 = time.perf_counter()
            yield await self._emit(
                bus,
                StepStartedEvent(run_id=run_id_str, step_name="retrieve_memories", step_order=ret_order),
            )

            primary_query = (state.retrieval_query or "").strip() or state.config.user_message.strip()
            user_msg = state.config.user_message.strip()
            search_filters = translate_query_filters(state.filters)

            results = await self._execute_dual_retrieval(primary_query, user_msg, state.config.user_id, search_filters)
            # If strict filters returned nothing, gracefully relax filters once for recall
            relaxed_filters = False
            if not results and search_filters is not None:
                relaxed_filters = True
                results = await self._execute_dual_retrieval(primary_query, user_msg, state.config.user_id, None)

            state.retrieval_results = results
            best = max((float(r["similarity"]) for r in results), default=0.0)
            ret_ms = round((time.perf_counter() - ret_t0) * 1000.0, 2)
            yield await self._emit(
                bus,
                MemoriesRetrievedEvent(
                    run_id=run_id_str,
                    query=primary_query,
                    attempt=attempt,
                    count=len(results),
                    memories=_summarize_retrieved(results),
                ),
            )
            yield await self._emit(
                bus,
                StepFinishedEvent(
                    run_id=run_id_str,
                    step_name="retrieve_memories",
                    step_order=ret_order,
                    duration_ms=ret_ms,
                    metadata={
                        "count": len(results),
                        "top_score": best,
                        "filters_applied": search_filters is not None and not relaxed_filters,
                        "filters_relaxed": relaxed_filters,
                    },
                ),
            )

            # Step A3: Retrieval Evaluation & Retry Decision
            state.step_counter += 1
            eval_order = state.step_counter
            eval_t0 = time.perf_counter()
            yield await self._emit(
                bus,
                StepStartedEvent(run_id=run_id_str, step_name="retrieval_evaluation", step_order=eval_order),
            )

            should_retry = False
            reason: str | None = None
            if not results:
                reason = "No memories were found. Try broader or more general user-side terms."
                should_retry = True
            else:
                if best < state.config.min_rerank_score:
                    reason = (
                        f"Best reranker score was {best:.4f}, below threshold "
                        f"({state.config.min_rerank_score:.4f}). Try different keywords or a broader angle."
                    )
                    should_retry = True

            can_retry_again = should_retry and state.retry_count < state.config.max_retrieval_retries
            if can_retry_again:
                state.retry_count += 1
                state.retry_feedback = reason
            else:
                state.retry_feedback = None

            eval_ms = round((time.perf_counter() - eval_t0) * 1000.0, 2)
            yield await self._emit(
                bus,
                StepFinishedEvent(
                    run_id=run_id_str,
                    step_name="retrieval_evaluation",
                    step_order=eval_order,
                    duration_ms=eval_ms,
                    metadata={
                        "retrying": can_retry_again,
                        "retry_count": state.retry_count,
                        "reason": state.retry_feedback,
                    },
                ),
            )

            if can_retry_again and reason is not None:
                yield await self._emit(
                    bus,
                    RetryTriggeredEvent(
                        run_id=run_id_str,
                        retry_count=state.retry_count,
                        reason=reason,
                        previous_query=primary_query,
                    ),
                )
                continue

            break

        # Step A4: Stream personalized response
        async for ev in self._step_stream_response(state, bus, run_id_str, run_t0):
            yield ev

    async def _execute_dual_retrieval(
        self,
        primary_query: str,
        user_msg: str,
        user_id,
        filters: SearchFilters | None,
    ) -> list[dict[str, Any]]:
        if not primary_query:
            return []
        if user_msg and user_msg != primary_query:
            primary_res, user_res = await asyncio.gather(
                self._single_retrieval(primary_query, user_id, filters),
                self._single_retrieval(user_msg, user_id, filters),
            )
            return _merge_retrieval_results(primary_res, user_res)
        return await self._single_retrieval(primary_query, user_id, filters)

    # ------------------------------------------------------------------
    # Mode B: Agentic Tool-Calling Loop
    # ------------------------------------------------------------------

    async def _run_agentic_mode(
        self,
        state: TurnState,
        bus: EventBus,
        run_id_str: str,
        run_t0: float,
    ) -> AsyncIterator[RunEvent]:
        registry = MemoryToolRegistry(
            user_id=state.config.user_id,
            session_factory=self._session_factory,
            conversation_id=state.config.conversation_id,
            embed_fn=self._embed_fn,
            retrieve_fn=self._retrieve_fn,
        )
        tools = registry.openai_tool_definitions()
        instructions = AGENTIC_SYSTEM_PROMPT.format(
            compaction_block=self._compaction_block(state), profile_block=state.profile_block,
        )
        input_items: list[dict[str, Any]] = list(self._ensure_user_message_in_history(state))

        final_text_from_loop: str | None = None

        for step_idx in range(state.config.max_agentic_steps):
            state.step_counter += 1
            step_order = state.step_counter
            step_t0 = time.perf_counter()
            yield await self._emit(
                bus,
                StepStartedEvent(run_id=run_id_str, step_name="agentic_step", step_order=step_order),
            )

            turn = await asyncio.wait_for(
                self._provider.create_tool_turn(
                    instructions=instructions,
                    input_items=input_items,
                    tools=tools,
                ),
                timeout=state.config.step_timeout_seconds,
            )
            state.usage.add(turn.usage)

            if not turn.tool_calls:
                state.intent = state.intent or ("personal" if state.retrieval_results else "general_knowledge")
                final_text_from_loop = turn.text
                step_ms = round((time.perf_counter() - step_t0) * 1000.0, 2)
                yield await self._emit(
                    bus,
                    StepFinishedEvent(
                        run_id=run_id_str,
                        step_name="agentic_step",
                        step_order=step_order,
                        duration_ms=step_ms,
                        metadata={"tool_calls": 0, "done": True},
                    ),
                )
                break

            state.intent = "personal"
            input_items.extend(turn.raw_output_items)

            # Execute tool calls concurrently when the model requests multiple in one turn
            for tc in turn.tool_calls:
                yield await self._emit(
                    bus,
                    ToolCalledEvent(
                        run_id=run_id_str,
                        tool_name=tc.name,
                        arguments=tc.arguments,
                        step=step_idx,
                    ),
                )

            outputs = await asyncio.gather(
                *(registry.execute(tc.name, tc.arguments) for tc in turn.tool_calls)
            )
            state.online_memory_changes = list(registry.online_memory_changes)

            for tc, (output_text, retrieved) in zip(turn.tool_calls, outputs):
                if retrieved:
                    state.retrieval_results = _merge_retrieval_results(state.retrieval_results, retrieved)
                    query_str = str(tc.arguments.get("query") or tc.arguments.get("memory_id") or "")
                    state.retrieval_query = query_str
                    yield await self._emit(
                        bus,
                        MemoriesRetrievedEvent(
                            run_id=run_id_str,
                            query=query_str,
                            attempt=step_idx,
                            count=len(retrieved),
                            memories=_summarize_retrieved(retrieved),
                        ),
                    )
                yield await self._emit(
                    bus,
                    ToolResultEvent(
                        run_id=run_id_str,
                        tool_name=tc.name,
                        summary=output_text[:240],
                        result_count=len(retrieved),
                        step=step_idx,
                    ),
                )
                input_items.append(
                    {
                        "type": "function_call_output",
                        "call_id": tc.call_id,
                        "output": output_text,
                    }
                )

            step_ms = round((time.perf_counter() - step_t0) * 1000.0, 2)
            yield await self._emit(
                bus,
                StepFinishedEvent(
                    run_id=run_id_str,
                    step_name="agentic_step",
                    step_order=step_order,
                    duration_ms=step_ms,
                    metadata={
                        "tool_calls": len(turn.tool_calls),
                        "done": False,
                        "tools": [
                            {
                                "tool_name": tc.name,
                                "arguments": tc.arguments,
                                "summary": output_text[:240],
                                "result_count": len(retrieved),
                            }
                            for tc, (output_text, retrieved) in zip(turn.tool_calls, outputs)
                        ],
                    },
                ),
            )

        # If the agentic loop already returned a direct text answer without hitting max_steps,
        # emit it cleanly; otherwise stream the final synthesis over collected memories.
        if final_text_from_loop:
            state.step_counter += 1
            resp_order = state.step_counter
            resp_t0 = time.perf_counter()
            yield await self._emit(
                bus,
                StepStartedEvent(run_id=run_id_str, step_name="respond", step_order=resp_order),
            )
            state.ttft_ms = (time.perf_counter() - run_t0) * 1000.0
            state.assistant_chunks.append(final_text_from_loop)
            yield await self._emit(bus, TokenDeltaEvent(run_id=run_id_str, delta=final_text_from_loop))
            yield await self._emit(
                bus,
                StepFinishedEvent(
                    run_id=run_id_str,
                    step_name="respond",
                    step_order=resp_order,
                    duration_ms=round((time.perf_counter() - resp_t0) * 1000.0, 2),
                    metadata={"chars": len(final_text_from_loop), "from_agentic_loop": True},
                ),
            )
        else:
            async for ev in self._step_stream_response(state, bus, run_id_str, run_t0):
                yield ev

    # ------------------------------------------------------------------
    # Shared Response Streaming Step
    # ------------------------------------------------------------------

    async def _step_stream_response(
        self,
        state: TurnState,
        bus: EventBus,
        run_id_str: str,
        run_t0: float,
    ) -> AsyncIterator[RunEvent]:
        state.step_counter += 1
        resp_order = state.step_counter
        resp_t0 = time.perf_counter()
        yield await self._emit(
            bus,
            StepStartedEvent(run_id=run_id_str, step_name="respond", step_order=resp_order),
        )

        memory_context = format_retrieval_results_for_prompt(state.retrieval_results)
        instructions = RESPONSE_SYSTEM_PROMPT.format(
            compaction_block=self._compaction_block(state),
            profile_block=state.profile_block,
            memory_context=memory_context,
        )
        messages = self._ensure_user_message_in_history(state)

        stream_usage = UsageStats()
        async for delta in self._provider.stream_text(
            instructions=instructions,
            messages=messages,
            usage_out=stream_usage,
        ):
            if state.ttft_ms is None:
                state.ttft_ms = (time.perf_counter() - run_t0) * 1000.0
            state.assistant_chunks.append(delta)
            yield await self._emit(bus, TokenDeltaEvent(run_id=run_id_str, delta=delta))

        state.usage.add(stream_usage)
        yield await self._emit(
            bus,
            StepFinishedEvent(
                run_id=run_id_str,
                step_name="respond",
                step_order=resp_order,
                duration_ms=round((time.perf_counter() - resp_t0) * 1000.0, 2),
                metadata={"chars": len(state.assistant_response)},
            ),
        )
