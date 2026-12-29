import { formatMs, sortedSteps, stepColor, stepLabel } from "@/lib/runs"
import type { AgentRun } from "@/types"

/** Each step's bar is offset by when it started and sized by how long it took. */
export default function StepWaterfall({ run }: { run: AgentRun }) {
  const steps = sortedSteps(run)
  if (steps.length === 0) {
    return <p className="text-xs text-muted-foreground">No step timings were recorded for this run.</p>
  }

  const spans = steps.map((step) => {
    const start = Date.parse(step.started_at)
    return { step, start, end: start + step.duration_ms }
  })
  const origin = Math.min(...spans.map((s) => s.start))
  const total = Math.max(...spans.map((s) => s.end)) - origin || 1

  return (
    <ol className="space-y-1.5">
      {spans.map(({ step, start }) => {
        const left = Math.min(((start - origin) / total) * 100, 99)
        const width = Math.min((step.duration_ms / total) * 100, 100 - left)
        return (
          <li
            key={step.id}
            className="grid grid-cols-[7.5rem_1fr_3.25rem] items-center gap-3 text-xs"
          >
            <span className="truncate text-muted-foreground">{stepLabel(step.step_name)}</span>
            <span className="relative h-1.5 rounded-full bg-muted" aria-hidden>
              <span
                className="absolute inset-y-0 min-w-1 rounded-full"
                style={{ left: `${left}%`, width: `${width}%`, backgroundColor: stepColor(step.step_name) }}
              />
            </span>
            <span className="text-right tabular-nums">{formatMs(step.duration_ms)}</span>
          </li>
        )
      })}
    </ol>
  )
}
