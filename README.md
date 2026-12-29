# Coherence

Coherence is a full-stack **personal memory engine and cross-agent memory layer** built on a custom async agent harness and a single ACID PostgreSQL 16 (`pgvector` + BM25/FTS + recursive-CTE knowledge graph) store. It extracts, versions, reconciles, and consolidates long-term user memory from conversations—and exposes that memory over **Streamable HTTP MCP** so external agents (Cursor, Claude, Grok Bot, ChatGPT custom MCP) can share the same persistent context.

[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react)](https://react.dev/)
[![Vite](https://img.shields.io/badge/Vite-7-646CFF?logo=vite)](https://vitejs.dev/)
[![Tailwind CSS](https://img.shields.io/badge/Tailwind%20CSS-4.1-38B2AC?logo=tailwind-css)](https://tailwindcss.com/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.128-009688?logo=fastapi)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%20%2B%20pgvector-316192?logo=postgresql)](https://www.postgresql.org/)
[![OpenAI](https://img.shields.io/badge/OpenAI-Responses%20API-412991?logo=openai)](https://openai.com/)
[![MCP](https://img.shields.io/badge/MCP-Streamable%20HTTP-0F172A)](https://modelcontextprotocol.io/)

**[Live Project Site](https://coherence-agent.vercel.app)** — hosted frontend on Vercel, API proxied to Railway + Neon PostgreSQL 16.

---

## Key Capabilities

- **Custom Async Agent Harness ([ADR-001](docs/adr-001-custom-agent-harness.md))** — Typed, zero-framework async runner (`backend/app/harness/`) built directly on OpenAI's async Responses API and a single `asyncpg` pool. Supports **two execution modes** (`Pipeline` deterministic RAG with active filter execution & retry loop vs. `Agentic` bounded parallel tool-calling loop), automatic token-budget context compaction (`conversation_compactions`), `asyncio.CancelledError` handling, and per-step DB tracing (`agent_runs` + `agent_run_steps`).
- **Single-Store Hybrid Retrieval (`pgvector` + BM25/FTS + Reranking)** — Stores 1536-dim float16 embeddings (`HALFVEC(1536)`) with a **partial HNSW index** (`WHERE superseded_by_id IS NULL`) + `hnsw.iterative_scan = relaxed_order` alongside an auto-maintained `TSVECTOR` column (`lakebase_bm25` on Neon PG16+, `GIN` fallback locally). Fuses dense + lexical candidates with **SQL Reciprocal Rank Fusion (RRF)** in one query, then reranks asynchronously with **Jina cross-encoder** (`httpx.AsyncClient`).
- **Cognitive Memory Engine**
  - **Multi-action atomic reflection** — Decomposes compound turns into independently undoable `create / update / merge` jobs in a Postgres `FOR UPDATE SKIP LOCKED` queue with exponential backoff retries and a stale-job reaper.
  - **Bi-temporal versioning & one-click ACID Undo** — Separates world time (`valid_from`, `valid_to`) from system time (`created_at`, `superseded_at`, `superseded_by_id`) and records exact `before_memory_ids` / `after_memory_ids` for deterministic single-transaction rollback.
  - **Recency × Importance × Relevance scoring + Pinned Core Profile** — Ebbinghaus exponential forgetting curve slowed by `access_count` reinforcement (with an `0.80` decay floor for `explicit`, `core`, and `procedural` memories), plus always-in-prompt core/procedural profile injection.
  - **Contradiction resolution** — Detects conflicting active facts (`cosine >= 0.55` + structured verification) and supersedes them with reversible `valid_to` closure inside the same transaction.
  - **Temporal Knowledge Graph (2-hop `WITH RECURSIVE` CTE)** — Extracts entities/aliases and directed relations into Postgres (`entities`, `memory_edges`) with per-user advisory locks, ego-hub (`User`) pruning, and 2-hop multi-hop recall expansion.
  - **Episodic → Semantic Consolidation** — Distills recurring episodic events (`POST /api/memory/consolidate`) into durable semantic patterns while preserving the underlying event history.
- **Remote MCP Server (`/mcp` & `/api/mcp`) + Scoped API Keys** — Streamable HTTP JSON-RPC 2.0 (`2025-03-26`) authenticated with `coh_` SHA-256 hashed Bearer keys (`memory:read`, `memory:write`). Exposes **7 tools** (`recall_memories`, `remember_fact`, `update_memory`, `get_memory_history`, `list_recent_memories`, `get_memory_graph`, `read_memory_file`) and **5 resources** (`memory://profile`, `memory://recent`, `memory://files/MEMORY.md`, `memory://files/USER.md`, `memory://files/STYLE.md`, plus dynamic `memory://files/topics/<slug>.md`).
- **Two-Tier Compiled Markdown Memory (`MEMORY.md`, `USER.md`, `STYLE.md`, `topics/*.md`)** — Compiles token-budgeted (`<= 1,000` tokens) working memory (`MEMORY.md`) directly from Postgres for every chat turn alongside editable virtual Markdown files grouped by cognitive kind and primary tag. Saving edits runs a 3-pass ACID diff-sync (exact unchanged skipped, fuzzy edits version-superseded, removed bullets soft-archived via `valid_to = now`) protected by ETag `409 Conflict` locking.
- **Memory Portability** — Export memories & graph as **JSON**, **Markdown**, or a ready-to-paste **System Prompt**; import from **Markdown notes**, **Coherence JSON**, or branched **ChatGPT `conversations.json`** exports with automatic deduplication.
- **Observability & Interactive UI** — Live **SSE Pipeline X-Ray** with clickable memory citations under every assistant message, **Memory Space** with semantic search, multi-facet filters, an **Interactive 2D Force-Directed Memory Graph**, and a **Markdown Memory Vault** editor, **Metrics Dashboard** (`/app/metrics` with P50/P95 latency, TTFT, Pipeline vs. Agentic comparisons, and step waterfalls), and **Integrations & Portability** (`/app/integrations`).

---

## Architecture

```mermaid
graph TD
  subgraph Clients["Clients & External Agents"]
    UI["React 19 SPA (Chat X-Ray · 2D Graph · Metrics · Integrations)"]
    MCP["External Agents (Cursor · Claude · Grok Bot · ChatGPT MCP)"]
  end

  subgraph Backend["FastAPI Backend (100% Async I/O)"]
    HR["Custom Async Harness (Pipeline Mode | Agentic Tool Loop)"]
    MW["Async Reflection + Mutation Worker (SKIP LOCKED · Backoff · Reaper)"]
    MCPS["Streamable HTTP MCP Server (/mcp · coh_ Bearer Auth)"]
    PORT["Export / Import (JSON · Markdown · System Prompt · ChatGPT)"]
  end

  subgraph Store["Single ACID Store: PostgreSQL 16 (Neon / Docker pgvector)"]
    PG_REL[("Relational + Compactions + Traces (UUIDv7 · TIMESTAMPTZ)")]
    PG_VEC[("pgvector HALFVEC(1536) Partial HNSW + BM25/FTS SQL RRF")]
    PG_KG[("Temporal Knowledge Graph (entities · memory_edges · WITH RECURSIVE)")]
  end

  UI -->|"SSE / REST"| HR
  UI -->|"REST"| PORT
  MCP -->|"JSON-RPC 2.0"| MCPS
  HR --> PG_VEC
  HR --> PG_KG
  HR --> PG_REL
  HR -.->|"post-turn async"| MW
  MW --> PG_VEC
  MW --> PG_KG
  MCPS --> PG_VEC
  MCPS --> PG_KG
  PORT --> PG_VEC
```

---

## Evaluation & Benchmarks (`COHERENCE_BENCH_V1`)

Coherence ships a versioned, reproducible benchmark suite (`backend/evals/`) spanning **27 memories** (including 3 bi-temporal supersession chains and 2 multi-hop entity chains), **25 queries across 6 slices** (`single_hop_semantic`, `exact_lexical`, `bi_temporal_supersession`, `multi_hop_graph`, `filtered_temporal`, `negative_general`), and **10 labeled reflection cases**.

### Live Benchmark Results (PostgreSQL 16 + `pgvector` + OpenAI `text-embedding-3-small` + Jina Reranker + GPT-6 Luna, `K = 5`)

| Configuration | Recall@5 | MRR@5 | NDCG@5 | Stale Leak | P50 (ms) | P95 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| `dense_only` (`HALFVEC` HNSW) | 0.968 | 1.000 | 0.972 | 0.000 | 2.5 | 3.4 |
| `lexical_only` (`tsvector` GIN) | 0.318 | 0.381 | 0.330 | 0.000 | 0.7 | 1.3 |
| `hybrid_rrf` (SQL RRF) | 0.968 | 1.000 | 0.972 | 0.000 | 5.6 | 7.2 |
| `hybrid_rrf_rerank` (+ Jina Cross-Encoder) | 0.944 | 0.952 | 0.931 | 0.000 | 286.5 | 366.2 |
| `hybrid_composite` (+ Decay & Importance) | 0.952 | 1.000 | 0.954 | 0.000 | 283.0 | 372.6 |
| **`hybrid_graph_2hop` (Full Stack)** | **1.000** | **1.000** | **0.993** | **0.000** | **291.8** | **401.6** |

- **1.000 Recall@5 across all 5 retrieval slices** (`single_hop_semantic`, `exact_lexical`, `bi_temporal_supersession`, `multi_hop_graph`, `filtered_temporal`) with **0.000 stale leaks** (enforced structurally by the partial HNSW index `WHERE superseded_by_id IS NULL`).
- **2-hop recursive-CTE graph traversal** with ego-hub (`User`) pruning and composite re-ranking achieves **1.000 Recall@5** on multi-hop entity queries (DB-only hybrid RRF P95 is `7.2ms`; full pipeline including remote Jina cross-encoder + 2-hop graph is `291.8ms` P50 / `401.6ms` P95).
- **Intent Routing (Retrieve vs. Skip General Knowledge):** **1.000 Accuracy · 1.000 Macro-F1** (25 queries).
- **Reflection Action Quality (`none | create | update | merge`):** **0.900 Accuracy · 0.722 Macro-F1 · 1.000 Multi-Action Pass Rate** (10 cases).
- **Pipeline vs. Agentic Mode (8-query live comparison):** `pipeline` achieved **0.938 retrieval Recall@5** (`2.50s` P50 total / `2.19s` P50 TTFT / `1,620` avg tokens / `$0.00496`), whereas `agentic` used **39% fewer tokens** (`988` avg tokens / `$0.00312` / `2.23s` P50) because it skipped redundant `search_memories` tool calls whenever the pinned Core/Procedural profile already answered the question (`0.312` explicit-tool Recall@5).

### Running the Eval Suite

```bash
cd backend

# 1. Deterministic offline Postgres 16 + pgvector ablation suite (zero API keys required)
TEST_DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5433/coherence" \
  uv run python -m evals.runner

# 2. Full live benchmark (OpenAI text-embedding-3-small + Jina reranker + GPT-6 Luna)
#    Evaluates retrieval ablations, intent routing F1, reflection F1, and Pipeline vs. Agentic mode:
uv run python -m evals.runner --live --eval-routing --eval-reflection --compare-modes --json-out eval_results.json
```

---

## Connecting External Agents via Remote MCP

Create a scoped `coh_` API key in **Integrations** (`/app/integrations`) or via `POST /api/keys`, then add Coherence to Cursor, Claude, or any Streamable HTTP MCP client:

```json
{
  "mcpServers": {
    "coherence": {
      "url": "https://<your-coherence-origin>/api/mcp",
      "headers": {
        "Authorization": "Bearer coh_<your_api_key>"
      }
    }
  }
}
```

---

## Local Development

### Prerequisites
- Python 3.11+ (`uv`)
- Node.js 18+
- Docker (for PostgreSQL 16 + `pgvector`)
- OpenAI API key (+ optional Jina API key for cross-encoder reranking)

### Quickstart

1. **Start PostgreSQL 16 + `pgvector`** (runs on port `5433`):
   ```bash
   docker compose up -d postgres
   ```

2. **Configure `backend/.env`** (copy from `backend/.env.example`):
   ```env
   DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/coherence
   OPENAI_API_KEY=your_openai_api_key
   JINA_API_KEY=your_jina_api_key
   JWT_SECRET=your_jwt_secret
   CORS_ORIGINS=http://localhost:5173
   ```

3. **Install backend deps, run Alembic migrations & seed the Demo persona:**
   ```bash
   cd backend
   uv sync --dev
   uv run alembic upgrade head
   uv run python -m scripts.seed_demo --reset   # add --fake-embeddings for offline seeding
   uv run uvicorn app.main:app --reload --port 8000
   ```

4. **Start the frontend:**
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
   Open http://localhost:5173 (Demo credentials: `Demo` / `demo1234`).

5. **Run the test suite (46 unit + real `pgvector` PG16 integration tests):**
   ```bash
   cd backend
   TEST_DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5433/coherence" uv run pytest -v
   ```

---

## API Overview

- **Auth (`/api/auth`):** `POST /register`, `POST /login`, `GET /me`, `POST /logout`, `POST /update-profile`
- **Chat & Traces (`/api/chat`):** `POST /` (supports `mode: "pipeline" | "agentic"` & SSE via `?stream_format=sse` / `Accept: text/event-stream`), `GET /runs` (aggregated metrics + recent runs), `GET /runs/{id}`, `GET /conversation/{id}/runs`, conversation CRUD & `/conversation/summarize`
- **Memory, Files & Graph (`/api/memory`):** `POST /create`, `GET /`, `GET /related`, `GET /graph`, `POST /consolidate`, `GET /files`, `GET/PUT /files/{path}`, `GET /export`, `POST /import`, `GET /mutation-queue`, `POST /mutation-queue/{job_id}/discard`, `GET /{id}/history`, `GET/PATCH/DELETE /{id}`
- **API Keys (`/api/keys`):** `POST /`, `GET /`, `DELETE /{id}`
- **Remote MCP (`/mcp`, `/api/mcp`):** `GET` discovery metadata, `POST` Streamable HTTP JSON-RPC 2.0

---

## Architecture Decision Records
- [ADR-001: Custom Async Agent Harness](docs/adr-001-custom-agent-harness.md)
