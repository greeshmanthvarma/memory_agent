import { Check } from "lucide-react"
import { motion, useReducedMotion } from "motion/react"
import { formatMs, sortedSteps, stepLabel } from "@/lib/runs"
import type { AgentRun } from "@/types"

interface LiveRunStatusProps {
  status: string
  run: AgentRun | null
}

/** Shown until the first token arrives: the current harness stage plus what already finished. */
export default function LiveRunStatus({ status, run }: LiveRunStatusProps) {
  const reduceMotion = useReducedMotion()

  return (
    <div className="flex justify-start">
      <div className="max-w-[95%] space-y-1.5 px-4 py-3">
        <div role="status" className="flex items-center gap-2.5 text-sm">
          <span className="size-2 shrink-0 animate-pulse rounded-full bg-foreground/60" aria-hidden />
          <motion.span
            key={status}
            initial={reduceMotion ? false : { opacity: 0, y: 3 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.18, ease: "easeOut" }}
          >
            {status}
          </motion.span>
        </div>
        {run && run.steps.length > 0 && (
          <ul className="flex flex-wrap gap-x-3 gap-y-1 pl-[18px] text-xs text-muted-foreground">
            {sortedSteps(run).map((step) => (
              <li key={step.id} className="inline-flex items-center gap-1 tabular-nums">
                <Check className="size-3" />
                {stepLabel(step.step_name)} {formatMs(step.duration_ms)}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
