export type MemoryType = "implicit" | "explicit"
export type MemoryKind = "semantic" | "episodic" | "procedural" | "core"
export type MemoryCategory = "fact" | "preference" | "event"
export type MemorySource = "chat" | "manual" | "mcp" | "import" | "calendar" | "photo"
export type MutationAction = "create" | "update" | "merge" | "none"

export interface Memory {
  id: string
  content: string
  summary_long: string | null
  memory_type: MemoryType
  kind: MemoryKind
  memory_category: MemoryCategory | null
  source: MemorySource
  conversation_id: string | null
  user_id: string
  importance_score: number
  confidence: number
  access_count: number
  tags: string[]
  valid_from: string
  valid_to: string | null
  superseded_by_id: string | null
  superseded_at: string | null
  last_accessed_at: string | null
  created_at: string
  updated_at: string
}

/** One result from GET /api/memory/related. */
export interface MemoryMatch {
  memory: Memory
  similarity: number
  rrf_score?: number
  composite_score?: number
  via_graph?: boolean
  graph_score?: number
}

export interface ConsolidationReport {
  events_scanned: number
  patterns_created: number
  created_memories: Memory[]
  skipped_duplicates: number
}

interface GraphNodeBase {
  id: string
  label: string
}

export interface MemoryGraphNode extends GraphNodeBase {
  kind: "memory"
  memory_id: string
  memory_type: MemoryType
  memory_category: MemoryCategory | null
  memory_kind: MemoryKind
  is_superseded: boolean
  importance_score: number
  tags: string[]
}

export interface EntityGraphNode extends GraphNodeBase {
  kind: "entity"
  entity_id: string
  entity_type: string
  aliases: string[]
}

export type GraphNode = MemoryGraphNode | EntityGraphNode

export interface GraphEdge {
  id: string
  source: string
  target: string
  label: string
  kind: "relation" | "mention" | "supersedes"
  /** Relations only: the memory that stated it and when it was true. */
  memory_id?: string
  valid_from?: string
  valid_to?: string | null
}

/** Response of GET /api/memory/graph. */
export interface MemoryGraph {
  nodes: GraphNode[]
  edges: GraphEdge[]
  stats: { memories: number; active_memories: number; entities: number; edges: number }
}

export interface Conversation {
  id: string
  title: string | null
}

export interface Message {
  id: string
  content: string
  role: "user" | "assistant"
  conversation_id?: string | null
  created_at?: string
  updated_at?: string
}

export interface User {
  id: string
  username: string
  email: string
  profile_picture: string | null
}

export interface MutationQueueItem {
  id: string
  created_at: string | null
  finished_at?: string | null
  status: "done" | "failed" | "pending" | "processing" | "discarded"
  before_memory_ids?: string[]
  after_memory_ids?: string[]
  retry_count?: number
  payload: {
    action: MutationAction
    reasoning?: string
    memory_content: string | null
    target_memory_ids: string[]
    conversation_id?: string | null
    tags?: string[]
    memory_category?: MemoryCategory | null
  }
}

export type AgentMode = "pipeline" | "agentic"
export type RunIntent = "personal" | "ambiguous" | "general_knowledge"

export interface RetrievedMemorySummary {
  id: string
  content: string
  similarity: number
  rrf_score: number
  composite_score?: number | null
  via_graph?: boolean
  memory_type: string
  memory_category: string | null
  tags: string[]
}

export interface QueryFilters {
  time_range?: "today" | "last_week" | "last_month" | "last_year" | "all"
  memory_category?: MemoryCategory
  memory_type?: MemoryType
  kind?: MemoryKind
  tags?: string[]
}

export interface RunToolCall {
  tool_name: string
  arguments: Record<string, unknown>
  summary: string
  result_count: number
}

/** Known keys written by the harness; every step only sets the ones it owns. */
export interface AgentRunStepMetadata {
  // load_context
  messages_loaded?: number
  compacted?: boolean
  // query_analysis
  intent?: RunIntent
  attempt?: number
  retrieval_query?: string | null
  filters?: QueryFilters
  // retrieve_memories
  count?: number
  top_score?: number
  filters_applied?: boolean
  filters_relaxed?: boolean
  // retrieval_evaluation
  retrying?: boolean
  retry_count?: number
  reason?: string | null
  // agentic_step
  tool_calls?: number
  tools?: RunToolCall[]
}

export interface AgentRunStep {
  id: string
  step_name: string
  step_order: number
  started_at: string
  duration_ms: number
  metadata: AgentRunStepMetadata
}

export interface AgentRun {
  id: string
  conversation_id: string | null
  mode: AgentMode
  intent: RunIntent | null
  retrieval_query: string | null
  retry_count: number
  retrieved_memories: RetrievedMemorySummary[]
  total_ms: number | null
  ttft_ms: number | null
  input_tokens: number | null
  output_tokens: number | null
  cost_usd: number | null
  created_at: string
  steps: AgentRunStep[]
}

/** Latencies are null when no run recorded one. */
export interface RunMetrics {
  total_runs: number
  avg_total_ms: number | null
  p50_total_ms: number | null
  p95_total_ms: number | null
  p50_ttft_ms: number | null
  retry_rate: number
  total_input_tokens: number
  total_output_tokens: number
  total_cost_usd: number
}

/** Response of GET /api/chat/runs. The summary covers every run, not just the listed ones. */
export interface AgentRunList {
  runs: AgentRun[]
  summary: RunMetrics & {
    by_intent: Record<string, number>
    by_mode: Record<AgentMode, RunMetrics>
  }
}

interface RunEventBase {
  run_id: string
  timestamp: string
}

/** Mirrors the RunEvent union in backend/app/harness/types.py. */
export type RunEvent = RunEventBase &
  (
    | { event: "run_started"; mode: AgentMode; conversation_id: string }
    | { event: "step_started"; step_name: string; step_order: number }
    | {
        event: "step_finished"
        step_name: string
        step_order: number
        duration_ms: number
        metadata: AgentRunStepMetadata
      }
    | {
        event: "intent_classified"
        intent: RunIntent
        retrieval_query: string | null
        filters: QueryFilters
        attempt: number
      }
    | {
        event: "memories_retrieved"
        query: string
        attempt: number
        count: number
        memories: RetrievedMemorySummary[]
      }
    | { event: "retry_triggered"; retry_count: number; reason: string; previous_query: string | null }
    | { event: "tool_called"; tool_name: string; arguments: Record<string, unknown>; step: number }
    | { event: "tool_result"; tool_name: string; summary: string; result_count: number; step: number }
    | {
        event: "compaction_triggered"
        messages_compacted: number
        tokens_before: number
        tokens_after: number
      }
    | { event: "token_delta"; delta: string }
    | {
        event: "run_completed"
        mode: AgentMode
        intent: RunIntent | null
        retrieval_query: string | null
        retry_count: number
        total_ms: number
        ttft_ms: number | null
        input_tokens: number
        output_tokens: number
        cost_usd: number
        retrieved_memories: RetrievedMemorySummary[]
      }
    | { event: "run_error"; error: string }
  )

export interface ApiError {
  detail: string | Array<{ msg: string }>
}

export interface CreateMemoryResponse {
  memory: Memory
  is_duplicate: boolean
  duplicate_type: "exact" | "semantic" | null
}
