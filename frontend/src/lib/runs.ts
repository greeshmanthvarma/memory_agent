import type {
  AgentMode,
  AgentRun,
  AgentRunStep,
  QueryFilters,
  RetrievedMemorySummary,
  RunEvent,
  RunToolCall,
} from "@/types"

// ---------------------------------------------------------------------------
// Labels & formatting
// ---------------------------------------------------------------------------

const STEP_LABELS: Record<string, string> = {
  load_context: "Load context",
  query_analysis: "Analyze query",
  retrieve_memories: "Retrieve memories",
  retrieval_evaluation: "Evaluate results",
  agentic_step: "Agent step",
  respond: "Respond",
}

const STEP_COLORS: Record<string, string> = {
  load_context: "var(--muted-foreground)",
  query_analysis: "var(--chart-1)",
  retrieve_memories: "var(--chart-2)",
  retrieval_evaluation: "var(--chart-4)",
  agentic_step: "var(--chart-5)",
  respond: "var(--chart-3)",
}

const INTENT_LABELS: Record<string, string> = {
  personal: "Personal",
  ambiguous: "Ambiguous",
  general_knowledge: "General knowledge",
}

export const MODE_LABELS: Record<AgentMode, string> = {
  pipeline: "Pipeline",
  agentic: "Agentic",
}

export function stepLabel(name: string): string {
  return STEP_LABELS[name] ?? name.replace(/_/g, " ")
}

export function stepColor(name: string): string {
  return STEP_COLORS[name] ?? "var(--muted-foreground)"
}

export function intentLabel(intent: string | null): string {
  return intent ? INTENT_LABELS[intent] ?? intent : "Unclassified"
}

export function formatMs(ms: number | null | undefined): string {
  if (ms == null) return "—"
  if (ms < 1) return "<1ms"
  if (ms < 1000) return `${Math.round(ms)}ms`
  return `${(ms / 1000).toFixed(ms < 10_000 ? 2 : 1)}s`
}

export function formatCost(usd: number | null | undefined): string {
  if (usd == null) return "—"
  if (usd === 0) return "$0"
  return usd < 0.01 ? `$${usd.toFixed(5)}` : `$${usd.toFixed(3)}`
}

export function pluralize(count: number, singular: string, plural = `${singular}s`): string {
  return `${count.toLocaleString()} ${count === 1 ? singular : plural}`
}

// ---------------------------------------------------------------------------
// Derived details (identical for live and persisted runs)
// ---------------------------------------------------------------------------

/** Graph neighbours have no reranker score, so fall back to their decayed composite score. */
export function relevanceScore(memory: RetrievedMemorySummary): number {
  return memory.via_graph ? memory.composite_score ?? 0 : memory.similarity
}

export function sortedSteps(run: AgentRun): AgentRunStep[] {
  return [...run.steps].sort((a, b) => a.step_order - b.step_order)
}

function lastStep(steps: AgentRunStep[], name: string): AgentRunStep | undefined {
  const matching = steps.filter((s) => s.step_name === name)
  return matching[matching.length - 1]
}

/** Total memories found. `retrieved_memories` itself is capped at the top 10. */
export function memoryCount(run: AgentRun): number {
  const lastRetrieval = lastStep(sortedSteps(run), "retrieve_memories")
  return Math.max(lastRetrieval?.metadata.count ?? 0, run.retrieved_memories.length)
}

export function describeFilters(filters: QueryFilters | undefined): string[] {
  if (!filters) return []
  return [
    filters.time_range && filters.time_range !== "all" && `Time: ${filters.time_range.replace(/_/g, " ")}`,
    filters.memory_category && `Category: ${filters.memory_category}`,
    filters.memory_type && `Type: ${filters.memory_type}`,
    filters.kind && `Kind: ${filters.kind}`,
    ...(filters.tags ?? []).map((tag) => `#${tag}`),
  ].filter((label): label is string => Boolean(label))
}

export interface RunDetails {
  filters: string[]
  filtersRelaxed: boolean
  retries: { query: string | null; reason: string }[]
  toolCalls: RunToolCall[]
}

export function runDetails(run: AgentRun): RunDetails {
  const steps = sortedSteps(run)
  const analyses = steps.filter((s) => s.step_name === "query_analysis")
  const evaluations = steps.filter((s) => s.step_name === "retrieval_evaluation")
  return {
    filters: describeFilters(lastStep(steps, "query_analysis")?.metadata.filters),
    filtersRelaxed: lastStep(steps, "retrieve_memories")?.metadata.filters_relaxed ?? false,
    // Analysis and evaluation steps are 1:1 per attempt.
    retries: evaluations.flatMap((step, attempt) =>
      step.metadata.retrying && step.metadata.reason
        ? [{ query: analyses[attempt]?.metadata.retrieval_query ?? null, reason: step.metadata.reason }]
        : [],
    ),
    toolCalls: steps.flatMap((s) => s.metadata.tools ?? []),
  }
}

// ---------------------------------------------------------------------------
// Live run state, folded from SSE events
// ---------------------------------------------------------------------------

export function createLiveRun(conversationId: string, mode: AgentMode): AgentRun {
  return {
    id: "",
    conversation_id: conversationId,
    mode,
    intent: null,
    retrieval_query: null,
    retry_count: 0,
    retrieved_memories: [],
    total_ms: null,
    ttft_ms: null,
    input_tokens: null,
    output_tokens: null,
    cost_usd: null,
    created_at: new Date().toISOString(),
    steps: [],
  }
}

export function applyRunEvent(run: AgentRun, event: RunEvent): AgentRun {
  switch (event.event) {
    case "run_started":
      return { ...run, id: event.run_id, mode: event.mode, created_at: event.timestamp }
    case "step_finished": {
      const finishedAt = new Date(event.timestamp).getTime()
      const step: AgentRunStep = {
        id: `${event.run_id}-${event.step_order}`,
        step_name: event.step_name,
        step_order: event.step_order,
        started_at: new Date(finishedAt - event.duration_ms).toISOString(),
        duration_ms: event.duration_ms,
        metadata: event.metadata,
      }
      return { ...run, steps: [...run.steps, step] }
    }
    case "intent_classified":
      return { ...run, intent: event.intent, retrieval_query: event.retrieval_query }
    case "memories_retrieved":
      return { ...run, retrieval_query: event.query, retrieved_memories: event.memories }
    case "retry_triggered":
      return { ...run, retry_count: event.retry_count }
    case "run_completed":
      return {
        ...run,
        mode: event.mode,
        intent: event.intent,
        retrieval_query: event.retrieval_query ?? run.retrieval_query,
        retry_count: event.retry_count,
        retrieved_memories: event.retrieved_memories,
        total_ms: event.total_ms,
        ttft_ms: event.ttft_ms,
        input_tokens: event.input_tokens,
        output_tokens: event.output_tokens,
        cost_usd: event.cost_usd,
      }
    default:
      return run
  }
}

/** Human-readable stage for the pending message, or null if the event doesn't change it. */
export function describeStage(run: AgentRun, event: RunEvent): string | null {
  const attempt = run.retry_count + 1
  switch (event.event) {
    case "compaction_triggered":
      return "Compacting earlier messages…"
    case "tool_called":
      return `Calling ${event.tool_name}…`
    case "step_started":
      switch (event.step_name) {
        case "load_context":
          return "Loading context…"
        case "query_analysis":
          return attempt > 1 ? `Rephrasing query (attempt ${attempt})…` : "Analyzing query…"
        case "retrieve_memories":
          return attempt > 1 ? `Retrying search (attempt ${attempt})…` : "Searching memories…"
        case "agentic_step":
          return run.steps.some((s) => s.metadata.tools?.length) ? "Reviewing results…" : "Deciding what to look up…"
        case "respond":
          return "Writing response…"
        default:
          return null
      }
    default:
      return null
  }
}

// ---------------------------------------------------------------------------
// Pairing persisted runs with chat messages
// ---------------------------------------------------------------------------

/**
 * Matches each run to the assistant message of the same turn, keyed by message id.
 * Turns are delimited by user messages because an assistant message's `created_at`
 * is its transaction start, which can predate the run it came from.
 */
export function pairRunsWithMessages(
  messages: { id: string; role: "user" | "assistant"; created_at?: string }[],
  runs: AgentRun[],
): Map<string, AgentRun> {
  const paired = new Map<string, AgentRun>()
  const ordered = [...runs].sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at))
  const replies = messages.filter((m) => m.role === "assistant")

  if (replies.length === ordered.length) {
    replies.forEach((message, i) => paired.set(message.id, ordered[i]))
    return paired
  }

  // Counts differ when a run failed or a message predates tracing.
  messages.forEach((message, i) => {
    if (message.role !== "user" || !message.created_at) return
    const nextUser = messages.findIndex((m, j) => j > i && m.role === "user")
    const turnEnd = nextUser === -1 ? messages.length : nextUser
    const reply = messages.slice(i + 1, turnEnd).find((m) => m.role === "assistant")
    if (!reply) return
    const from = Date.parse(message.created_at)
    const to = messages[nextUser]?.created_at ? Date.parse(messages[nextUser].created_at!) : Infinity
    const run = ordered.find((r) => Date.parse(r.created_at) >= from && Date.parse(r.created_at) < to)
    if (run) paired.set(reply.id, run)
  })
  return paired
}
