import { useRef } from "react"
import { ChevronDown, RotateCcw } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import RunDetails from "@/components/runs/RunDetails"
import { formatMs, intentLabel, memoryCount, MODE_LABELS } from "@/lib/runs"
import { pluralize } from "@/lib/utils"
import type { AgentRun } from "@/types"

interface PipelineXRayProps {
  run: AgentRun
  onSelectMemory: (memoryId: string) => void
}

export default function PipelineXRay({ run, onSelectMemory }: PipelineXRayProps) {
  const panelRef = useRef<HTMLDivElement>(null)

  return (
    <Collapsible className="mt-1 px-4">
      <CollapsibleTrigger className="group inline-flex max-w-full cursor-pointer flex-wrap items-center gap-x-2.5 gap-y-1 rounded-2xl border bg-background/40 py-1 pr-2.5 pl-1.5 text-xs text-muted-foreground backdrop-blur-xl transition-colors outline-none hover:bg-accent/50 hover:text-foreground focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50">
        <Badge variant="secondary">{MODE_LABELS[run.mode] ?? run.mode}</Badge>
        <Badge variant="outline">{intentLabel(run.intent)}</Badge>
        <span>{pluralize(memoryCount(run), "memory", "memories")}</span>
        {run.retry_count > 0 && (
          <span className="inline-flex items-center gap-1 text-foreground">
            <RotateCcw className="size-3" />
            {pluralize(run.retry_count, "retry", "retries")}
          </span>
        )}
        {run.ttft_ms != null && <span className="tabular-nums">First token {formatMs(run.ttft_ms)}</span>}
        <span className="tabular-nums">Total {formatMs(run.total_ms)}</span>
        <ChevronDown className="size-3.5 transition-transform duration-200 group-data-[state=open]:rotate-180" />
        <span className="sr-only">Show how this answer was produced</span>
      </CollapsibleTrigger>
      <CollapsibleContent
        // The last reply sits just above the input, so its panel would otherwise open out of view.
        onAnimationEnd={(e) => {
          if (e.target === e.currentTarget && e.currentTarget.dataset.state === "open") {
            panelRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" })
          }
        }}
        className="overflow-hidden data-[state=closed]:animate-collapsible-up data-[state=open]:animate-collapsible-down motion-reduce:animate-none"
      >
        <div ref={panelRef} className="mt-2 rounded-xl border bg-card/60 p-4 backdrop-blur-xl">
          <RunDetails run={run} onSelectMemory={onSelectMemory} />
        </div>
      </CollapsibleContent>
    </Collapsible>
  )
}
