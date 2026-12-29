import { ArrowRight, ChevronDown, RotateCcw } from "lucide-react"
import { Link } from "react-router-dom"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import RunDetails from "@/components/runs/RunDetails"
import { formatCost, formatMs, intentLabel, memoryCount, MODE_LABELS } from "@/lib/runs"
import { formatRelativeTime, pluralize } from "@/lib/utils"
import type { AgentRun } from "@/types"

interface RunRowProps {
  run: AgentRun
  onSelectMemory: (memoryId: string) => void
}

export default function RunRow({ run, onSelectMemory }: RunRowProps) {
  const tokens = (run.input_tokens ?? 0) + (run.output_tokens ?? 0)

  return (
    <Collapsible>
      <CollapsibleTrigger className="group flex w-full cursor-pointer items-center gap-4 px-4 py-3 text-left transition-colors outline-none hover:bg-accent/50 focus-visible:bg-accent/50 sm:px-6">
        <Badge variant="secondary" className="hidden w-18 sm:inline-flex">{MODE_LABELS[run.mode] ?? run.mode}</Badge>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm">
            {run.retrieval_query || <span className="text-muted-foreground">Answered without searching</span>}
          </span>
          <span className="flex flex-wrap items-center gap-x-2.5 text-xs text-muted-foreground">
            <span className="sm:hidden">{MODE_LABELS[run.mode] ?? run.mode}</span>
            <span>{intentLabel(run.intent)}</span>
            <span>{pluralize(memoryCount(run), "memory", "memories")}</span>
            {run.retry_count > 0 && (
              <span className="inline-flex items-center gap-1 text-foreground">
                <RotateCcw className="size-3" />
                {pluralize(run.retry_count, "retry", "retries")}
              </span>
            )}
          </span>
        </span>
        <span className="hidden w-24 text-right text-xs text-muted-foreground tabular-nums md:block">
          <span className="block">{tokens.toLocaleString()} tokens</span>
          <span className="block">{formatCost(run.cost_usd)}</span>
        </span>
        <span className="w-20 shrink-0 text-right text-xs tabular-nums sm:w-24">
          <span className="block text-sm">{formatMs(run.total_ms)}</span>
          <span className="block text-muted-foreground">first {formatMs(run.ttft_ms)}</span>
        </span>
        <span className="hidden w-16 text-right text-xs text-muted-foreground sm:block">
          {formatRelativeTime(run.created_at)}
        </span>
        <ChevronDown className="size-4 shrink-0 text-muted-foreground transition-transform duration-200 group-data-[state=open]:rotate-180" />
      </CollapsibleTrigger>
      <CollapsibleContent className="overflow-hidden data-[state=closed]:animate-collapsible-up data-[state=open]:animate-collapsible-down motion-reduce:animate-none">
        <div className="space-y-4 px-4 pt-1 pb-5 sm:px-6">
          <RunDetails run={run} onSelectMemory={onSelectMemory} />
          {run.conversation_id ? (
            <Button asChild variant="outline" size="sm">
              <Link to={`/app/chat/${run.conversation_id}`}>
                Open conversation
                <ArrowRight />
              </Link>
            </Button>
          ) : (
            <p className="text-xs text-muted-foreground">The conversation for this run was deleted.</p>
          )}
        </div>
      </CollapsibleContent>
    </Collapsible>
  )
}
