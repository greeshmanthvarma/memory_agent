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
- **Raw Conversation Search** — Searches the user's original messages with PostgreSQL full-text search. Agentic chat and MCP clients can fetch the surrounding turns to recover exact wording and context alongside distilled memories.
- **Cognitive Memory Engine**
  - **Immediate memory writes** — Agentic chat saves explicit memories, versions corrections, and archives memories on request.
  - **Multi-action atomic reflection** — Decomposes compound turns into independently undoable `create / update / merge` jobs in a Postgres `FOR UPDATE SKIP LOCKED` queue with exponential backoff retries and a stale-job reaper.
  - **Bi-temporal versioning & one-click ACID Undo** — Separates world time (`valid_from`, `valid_to`) from system time (`created_at`, `superseded_at`, `superseded_by_id`) and records exact `before_memory_ids` / `after_memory_ids` for deterministic single-transaction rollback.
  - **Recency × Importance × Relevance scoring + Pinned Core Profile** — Ebbinghaus exponential forgetting curve slowed by `access_count` reinforcement (with an `0.80` decay floor for `explicit`, `core`, and `procedural` memories), plus always-in-prompt core/procedural profile injection.
  - **Contradiction resolution** — Detects conflicting active facts (`cosine >= 0.55` + structured verification) and supersedes them with reversible `valid_to` closure inside the same transaction.
  - **Temporal Knowledge Graph (2-hop `WITH RECURSIVE` CTE)** — Extracts entities/aliases and directed relations into Postgres (`entities`, `memory_edges`) with per-user advisory locks, ego-hub (`User`) pruning, and 2-hop multi-hop recall expansion.
  - **Episodic → Semantic Consolidation** — Distills recurring episodic events (`POST /api/memory/consolidate`) into durable semantic patterns while preserving the underlying event history.
- **Remote MCP Server (`/mcp` & `/api/mcp`) + Scoped API Keys** — Streamable HTTP JSON-RPC 2.0 (`2025-03-26`) authenticated with `coh_` SHA-256 hashed Bearer keys (`memory:read`, `memory:write`). Exposes **9 tools** (`recall_memories`, `remember_fact`, `update_memory`, `get_memory_history`, `list_recent_memories`, `get_memory_graph`, `read_memory_file`, `search_conversations`, `fetch_conversation`) and **5 resources** (`memory://profile`, `memory://recent`, `memory://files/MEMORY.md`, `memory://files/USER.md`, `memory://files/STYLE.md`, plus dynamic `memory://files/topics/<slug>.md`).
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

## Evaluation & Benchmarks

Coherence includes a CI golden suite with 27 memories and 25 queries, plus a stress suite with 410 memories, 100 queries across six slices, and 10 labeled reflection cases. The stress corpus includes 300 topically overlapping distractors and more than 35 chains of superseded memories.

### Live Stress Benchmark (410 Memories · 85 Retrieval Queries · OpenAI `text-embedding-3-small` + PostgreSQL 16 `pgvector`, `K = 5`)

| Configuration | Recall@5 | MRR@5 | NDCG@5 | Multi-Hop Recall@5 | Stale Leak | P50 (ms) | P95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `markdown_working_only` (`MEMORY.md` only) | 0.123 | 0.065 | 0.079 | 0.000 | 0.000 | 5.9 | 20.9 |
| `lexical_only` (`tsvector` GIN) | 0.251 | 0.306 | 0.262 | 0.233 | 0.000 | 0.3 | 0.4 |
| `dense_only` (`HALFVEC` HNSW) | 0.965 | 0.994 | 0.969 | 0.700 | 0.000 | 2.2 | 2.4 |
| `hybrid_rrf` (SQL RRF) | 0.965 | 0.994 | 0.969 | 0.700 | 0.000 | 5.6 | 9.6 |
| `hybrid_composite` (+ Decay & Importance) | 0.965 | 0.967 | 0.947 | 0.700 | 0.000 | 6.0 | 8.4 |
| **`hybrid_graph_2hop` (Full Postgres Stack)** | **0.984** | **0.967** | **0.960** | **0.867** | **0.000** | **6.8** | **10.3** |

- **98.4% Recall@5 across 410 memories (300 hard distractors) & 85 retrieval queries** at **10.3ms P95** end-to-end DB retrieval latency (`6.8ms` P50).
- **+16.7 pts multi-hop recall lift** (`70.0% → 86.7%` Recall@5 across 5 two-hop entity chains) from recursive-CTE graph expansion with ego-hub (`User`) pruning (`93.3%` with Jina cross-encoder reranking).
- **0.0% stale-fact leak rate** across 35+ superseded chains (enforced structurally by the partial HNSW index `WHERE superseded_by_id IS NULL`).
- **Two-tier justification:** `markdown_working_only` covers core identity & style rules in `MEMORY.md` (`12.3%` overall Recall@5) while Postgres hybrid + 2-hop graph handles deep, lexical, temporal, and multi-hop recall (`98.4%`).

### Public Benchmark (`LongMemEval-S`, 60-Question Stratified Subset)

The runner samples 10 questions per category from the cleaned ICLR 2025 dataset (seed 42). It ranks sessions using PostgreSQL full-text search over raw messages, hybrid retrieval over dated session extracts embedded with `text-embedding-3-small`, and reciprocal rank fusion of the two lists. [Official LongMemEval dataset](https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned)

| Retrieval configuration | Session Recall@5 | Session NDCG@5 |
|---|---:|---:|
| Episodic transcripts only | 79.89% | 0.6894 |
| Derived hybrid only | 97.67% | 0.9474 |
| Dual-layer fusion | 96.50% | 0.8947 |

`gpt-6-luna` answers from the top five fused sessions and grades each answer against the official reference.

| Question category | Correct / total | QA accuracy |
|---|---:|---:|
| Single-session user | 10 / 10 | 100.00% |
| Single-session assistant | 10 / 10 | 100.00% |
| Single-session preference | 1 / 10 | 10.00% |
| Multi-session | 7 / 10 | 70.00% |
| Temporal reasoning | 7 / 10 | 70.00% |
| Knowledge update | 9 / 10 | 90.00% |
| **Overall** | **44 / 60** | **73.33%** |

The answer prompt averages **14,856.8 input tokens** versus an estimated **103,880.2 tokens** for the full history with the same instructions, a **6.99× compression ratio**. The API reports retrieved prompt tokens, and `o200k_base` estimates full-context tokens.

### Running the Eval Suite

```bash
cd backend

# 1. Deterministic offline Postgres 16 + pgvector ablation suite (zero API keys required)
TEST_DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5433/coherence" \
  uv run python -m evals.runner --suite stress

# 2. Live 410-memory / 100-query stress benchmark (real OpenAI embeddings + Postgres 16 pgvector)
uv run python -m evals.runner --suite stress --live --no-rerank --json-out eval_results.json

# 3. Full live benchmark including Jina reranker, intent routing F1, and reflection F1:
uv run python -m evals.runner --suite stress --live --eval-routing --eval-reflection

# 4. Public LongMemEval-S evaluation with live retrieval and QA
uv run python -m evals.longmemeval_runner --limit 60 --seed 42 --live --qa --json-out .cache/longmemeval_60_results.json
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
- **Chat & Traces (`/api/chat`):** `POST /` (supports `mode: "pipeline" | "agentic"` & SSE via `?stream_format=sse` / `Accept: text/event-stream`), `GET /runs` (aggregated metrics + recent runs), `GET /runs/{id}`, `GET /conversation/{id}/runs`, conversation CRUD & `/conversation/summarize`. Search your past messages with `GET /api/chat/transcripts/search?query=…&limit=10`.
- **Memory, Files & Graph (`/api/memory`):** `POST /create`, `GET /`, `GET /related`, `GET /graph`, `POST /consolidate`, `GET /files`, `GET/PUT /files/{path}`, `GET /export`, `POST /import`, `GET /mutation-queue`, `POST /mutation-queue/{job_id}/discard`, `GET /{id}/history`, `GET/PATCH/DELETE /{id}`
- **API Keys (`/api/keys`):** `POST /`, `GET /`, `DELETE /{id}`
- **Remote MCP (`/mcp`, `/api/mcp`):** `GET` discovery metadata, `POST` Streamable HTTP JSON-RPC 2.0

---

## Architecture Decision Records
- [ADR-001: Custom Async Agent Harness](docs/adr-001-custom-agent-harness.md)
