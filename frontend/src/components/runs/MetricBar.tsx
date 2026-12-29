import { cn } from "@/lib/utils"

interface MetricBarProps {
  label: string
  /** Shared width so bars in the same group line up. */
  labelClassName: string
  value: string
  /** Bar length from 0 to 1. */
  fraction: number
  color: string
}

export default function MetricBar({ label, labelClassName, value, fraction, color }: MetricBarProps) {
  return (
    <div className="grid grid-cols-[auto_1fr_auto] items-center gap-3 text-sm">
      <span className={cn("truncate text-muted-foreground", labelClassName)}>{label}</span>
      <span className="h-2 overflow-hidden rounded-full bg-muted" aria-hidden>
        <span
          className="block h-full rounded-full"
          style={{ width: `${Math.min(Math.max(fraction, 0), 1) * 100}%`, backgroundColor: color }}
        />
      </span>
      <span className="min-w-[4.25rem] text-right tabular-nums">{value}</span>
    </div>
  )
}
