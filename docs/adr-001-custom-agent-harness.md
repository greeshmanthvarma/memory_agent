# ADR-001: Migrating from LangGraph to a Custom Async Agent Harness

- **Status:** Accepted
- **Date:** 2026-12-28

## Context

Coherence v1 orchestrated chat turns with LangGraph (`StateGraph` + `AsyncPostgresSaver`) and `langchain-openai`. As we evolved Coherence into v2—single-store PostgreSQL (`pgvector` + BM25), live SSE trace streaming, token-budgeted context compaction, and A/B benchmarking of deterministic RAG vs. agentic tool calling—LangGraph introduced more friction than leverage:

1. **Duplicate Postgres drivers & split-brain conversation history:** `AsyncPostgresSaver` required a separate `psycopg_pool` connection pool alongside SQLAlchemy's `asyncpg` pool and duplicated conversation history in opaque checkpoint blobs separate from `messages`.
2. **Over-abstracted control flow:** Our production chat graph was 4 nodes with a bounded 2-retry loop—not a multi-day human-in-the-loop pause/resume workflow.
3. **Opaque streaming & telemetry:** Filtering `graph.astream(stream_mode=["messages", "updates"])` made typed SSE event emission (intent, filters, rerank scores, retries, TTFT, token cost) brittle and coupled to framework internals.
4. **Dependency footprint:** LangGraph + LangChain + LangSmith + `psycopg_pool` pulled in 22 extra packages while half of `llm_service.py` already used the raw OpenAI Responses API directly.

## Decision

We replaced LangGraph and `langchain-openai` with a minimal, typed async harness under `backend/app/harness/`:

- **`OpenAIResponsesProvider` (`provider.py`):** Direct `AsyncOpenAI` wrapper supporting strict structured outputs (`responses.parse`), native token streaming (`responses.stream`), function-tool turns (`responses.create`), and token/cost accounting.
- **Typed `RunEvent` bus & `AgentRunRecorder` (`types.py`, `events.py`):** Every step emits strongly typed events that feed **both** Server-Sent Events (`Accept: text/event-stream`) and automatic persistence into `agent_runs` / `agent_run_steps`.
- **Single-source-of-truth context compaction (`context.py`):** Reads directly from `messages` + `conversation_compactions` via `asyncpg`, compacting older turns once a token budget is exceeded without duplicating state.
- **Dual execution modes (`runner.py`, `tools.py`):**
  - `pipeline`: deterministic `load_context → query_analysis (with active filters) → parallel hybrid retrieve/rerank → evaluate/retry → stream respond`
  - `agentic`: bounded tool-calling loop (`search_memories`, `get_memory_history`) over the same retrieval stack, enabling direct Recall/Latency/Cost comparison in our eval suite.

## Consequences

- **Positive:** Single `asyncpg` pool; single source of truth for conversation history; clean `asyncio.CancelledError` and per-step timeout handling; first-class SSE trace streaming and DB telemetry; 22 fewer packages; sub-second unit testing via injected `LLMProvider` doubles.
- **Tradeoff:** If Coherence ever requires multi-day human-in-the-loop pause/resume mid-turn, we would need to persist explicit resumable state (whereas durable background mutations are already handled by `memory_mutation_queue`).
