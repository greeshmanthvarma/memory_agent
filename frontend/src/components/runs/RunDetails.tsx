import type { ReactNode } from "react"
import { RotateCcw, Search, Wrench } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Separator } from "@/components/ui/separator"
import MemoryCitations from "@/components/runs/MemoryCitations"
import StepWaterfall from "@/components/runs/StepWaterfall"
import { formatCost, memoryCount, runDetails } from "@/lib/runs"
import { pluralize } from "@/lib/utils"
import type { AgentRun } from "@/types"

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h4 className="text-xs font-medium text-muted-foreground">{title}</h4>
      {children}
    </section>
  )
}

interface RunDetailsProps {
  run: AgentRun
  onSelectMemory: (memoryId: string) => void
}

/** Full trace of one run: what was searched, why it retried, what it cited, and where time went. */
export default function RunDetails({ run, onSelectMemory }: RunDetailsProps) {
  const { filters, filtersRelaxed, retries, toolCalls } = runDetails(run)
  const found = memoryCount(run)
  const shown = run.retrieved_memories.length
  const skippedRetrieval = run.intent === "general_knowledge" && found === 0

  return (
    <div className="space-y-4">
      <Section title="Retrieval">
        {skippedRetrieval ? (
          <p className="text-xs">Skipped. This question didn't need personal memories.</p>
        ) : (
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <Search className="size-3.5 shrink-0 text-muted-foreground" />
            <span className="min-w-0 break-words">{run.retrieval_query || "No search query recorded"}</span>
            {filters.map((filter) => (
              <Badge key={filter} variant="outline" className="font-normal">{filter}</Badge>
            ))}
            {filtersRelaxed && (
              <span className="text-muted-foreground">Filters matched nothing, so they were relaxed.</span>
            )}
          </div>
        )}
      </Section>

      {retries.length > 0 && (
        <Section title="Retries">
          <ul className="space-y-1.5 text-xs">
            {retries.map((retry, i) => (
              <li key={i} className="flex gap-2">
                <RotateCcw className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" />
                <span className="min-w-0 break-words">
                  {retry.query && <span className="text-muted-foreground">“{retry.query}” </span>}
                  {retry.reason}
                </span>
              </li>
            ))}
          </ul>
        </Section>
      )}

      {toolCalls.length > 0 && (
        <Section title="Tool calls">
          <ul className="space-y-2 text-xs">
            {toolCalls.map((call, i) => (
              <li key={i} className="flex gap-2">
                <Wrench className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" />
                <div className="min-w-0 space-y-0.5">
                  <p className="break-words">
                    <code className="font-mono">{call.tool_name}</code>{" "}
                    <span className="text-muted-foreground">
                      {Object.entries(call.arguments)
                        .filter(([, value]) => value != null && !(Array.isArray(value) && value.length === 0))
                        .map(([key, value]) => `${key}: ${typeof value === "string" ? value : JSON.stringify(value)}`)
                        .join(", ")}
                    </span>
                  </p>
                  <p className="line-clamp-2 text-muted-foreground">
                    {call.result_count > 0
                      ? `Found ${pluralize(call.result_count, "memory", "memories")}`
                      : call.summary}
                  </p>
                </div>
              </li>
            ))}
          </ul>
        </Section>
      )}

      {shown > 0 && (
        <Section title={found > shown ? `Memories (top ${shown} of ${found})` : "Memories"}>
          <MemoryCitations memories={run.retrieved_memories} onSelect={onSelectMemory} />
        </Section>
      )}

      <Separator />

      <Section title="Latency by step">
        <StepWaterfall run={run} />
      </Section>

      <p className="text-xs text-muted-foreground tabular-nums">
        {(run.input_tokens ?? 0).toLocaleString()} tokens in, {(run.output_tokens ?? 0).toLocaleString()} out
        {run.cost_usd != null && `, ${formatCost(run.cost_usd)} estimated`}
      </p>
    </div>
  )
}
