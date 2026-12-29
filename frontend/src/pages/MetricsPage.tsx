import { useCallback, useEffect, useState } from 'react'
import { Activity, RefreshCw } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { useAuth } from '@/AuthContext'
import MemoryDialog from '@/components/memory/MemoryDialog'
import MetricBar from '@/components/runs/MetricBar'
import RunRow from '@/components/runs/RunRow'
import ThemeToggle from '@/components/ThemeToggle'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Separator } from '@/components/ui/separator'
import { SidebarTrigger } from '@/components/ui/sidebar'
import { Skeleton } from '@/components/ui/skeleton'
import { useMemoryInspector } from '@/hooks/use-memory-inspector'
import { formatCost, formatMs, intentLabel, MODE_LABELS } from '@/lib/runs'
import { cn, pluralize } from '@/lib/utils'
import type { AgentMode, AgentRunList, RunMetrics } from '@/types'

const RUN_LIMIT = 50
const MODE_COLORS: Record<AgentMode, string> = { pipeline: 'var(--chart-1)', agentic: 'var(--chart-2)' }
const MODES = Object.keys(MODE_COLORS) as AgentMode[]
const INTENTS = ['personal', 'ambiguous', 'general_knowledge']
const CARD_CLASS = 'gap-4 bg-card/60 py-5 backdrop-blur-xl'

const COMPARISONS: { label: string; value: (m: RunMetrics) => number | null; format: (value: number | null) => string }[] = [
  { label: 'P50 latency', value: (m) => m.p50_total_ms, format: formatMs },
  { label: 'P95 latency', value: (m) => m.p95_total_ms, format: formatMs },
  { label: 'P50 time to first token', value: (m) => m.p50_ttft_ms, format: formatMs },
  { label: 'Average cost per run', value: (m) => (m.total_runs ? m.total_cost_usd / m.total_runs : null), format: formatCost },
]

const compactNumber = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 })

function percent(fraction: number): string {
  return `${Math.round(fraction * 100)}%`
}

function noop() {}

function Kpi({ label, value, detail, className }: { label: string; value: string; detail: string; className?: string }) {
  return (
    <Card className={cn(CARD_CLASS, 'gap-1 px-5', className)}>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="text-2xl font-semibold tracking-tight tabular-nums">{value}</p>
      <p className="text-xs text-muted-foreground tabular-nums">{detail}</p>
    </Card>
  )
}

function ModeComparison({ byMode }: { byMode: Record<AgentMode, RunMetrics> }) {
  const unused = MODES.find((mode) => byMode[mode].total_runs === 0)
  return (
    <Card className={cn(CARD_CLASS, 'lg:col-span-3')}>
      <CardHeader>
        <CardTitle>Pipeline vs. Agentic</CardTitle>
        <CardDescription>
          {unused
            ? `No ${MODE_LABELS[unused]} runs yet. Switch modes at the top of a chat to compare.`
            : 'Shorter bars are faster or cheaper.'}
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-x-8 gap-y-5 sm:grid-cols-2">
        {COMPARISONS.map(({ label, value, format }) => {
          const max = Math.max(...MODES.map((mode) => value(byMode[mode]) ?? 0)) || 1
          return (
            <div key={label} className="space-y-1.5">
              <h4 className="text-sm">{label}</h4>
              {MODES.map((mode) => (
                <MetricBar
                  key={mode}
                  label={MODE_LABELS[mode]}
                  labelClassName="w-16"
                  value={format(value(byMode[mode]))}
                  fraction={(value(byMode[mode]) ?? 0) / max}
                  color={MODE_COLORS[mode]}
                />
              ))}
            </div>
          )
        })}
        <div className="flex flex-wrap gap-1.5 sm:col-span-2">
          {MODES.map((mode) => (
            <Badge key={mode} variant="outline" className="font-normal">
              <span className="size-2 rounded-full" style={{ backgroundColor: MODE_COLORS[mode] }} />
              {MODE_LABELS[mode]}: {pluralize(byMode[mode].total_runs, 'run')}
            </Badge>
          ))}
        </div>
      </CardContent>
    </Card>
  )
}

function IntentDistribution({ byIntent, total }: { byIntent: Record<string, number>; total: number }) {
  const intents = [...INTENTS, ...Object.keys(byIntent).filter((intent) => !INTENTS.includes(intent))]
  return (
    <Card className={cn(CARD_CLASS, 'lg:col-span-2')}>
      <CardHeader>
        <CardTitle>Intent distribution</CardTitle>
        <CardDescription>General knowledge questions skip memory search entirely.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {intents.map((intent) => {
          const count = byIntent[intent] ?? 0
          return (
            <MetricBar
              key={intent}
              label={intent === 'unclassified' ? 'Unclassified' : intentLabel(intent)}
              labelClassName="w-32"
              value={`${count.toLocaleString()} (${percent(count / total)})`}
              fraction={count / total}
              color="var(--chart-3)"
            />
          )
        })}
      </CardContent>
    </Card>
  )
}

function MetricsSkeleton() {
  return (
    <div className="space-y-6" role="status" aria-label="Loading metrics">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        {Array.from({ length: 5 }, (_, i) => (
          <Skeleton key={i} className={cn('h-28 rounded-xl', i === 4 && 'col-span-2 lg:col-span-1')} />
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-5">
        <Skeleton className="h-64 rounded-xl lg:col-span-3" />
        <Skeleton className="h-64 rounded-xl lg:col-span-2" />
      </div>
      <Skeleton className="h-64 rounded-xl" />
    </div>
  )
}

export default function MetricsPage() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const inspector = useMemoryInspector()
  const [data, setData] = useState<AgentRunList | null>(null)
  const [isLoading, setIsLoading] = useState(true)

  const fetchRuns = useCallback(async () => {
    setIsLoading(true)
    try {
      const response = await fetch(`/api/chat/runs?limit=${RUN_LIMIT}`, { credentials: 'include' })
      if (!response.ok) throw new Error('Failed to load metrics')
      setData(await response.json())
    } catch {
      toast.error('Failed to load metrics')
    } finally {
      setIsLoading(false)
    }
  }, [])

  useEffect(() => {
    if (!user) { navigate('/', { replace: true }); return }
    fetchRuns()
  }, [user, navigate, fetchRuns])

  const summary = data?.summary
  const isEmpty = summary?.total_runs === 0

  return (
    <div className="flex h-full flex-col">
      <div className="sticky top-0 z-10 flex items-center justify-between gap-2 border-b border-border/40 px-4 py-2">
        <div className="flex items-center gap-2">
          <div className="shrink-0 md:hidden">
            <SidebarTrigger />
          </div>
          <h1 className="text-lg font-semibold">Metrics</h1>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            className="h-8 cursor-pointer text-xs"
            onClick={fetchRuns}
            disabled={isLoading}
          >
            <RefreshCw className={cn('size-3.5', isLoading && 'animate-spin')} />
            Refresh
          </Button>
          <ThemeToggle />
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-6 md:px-6">
        <div className="mx-auto h-full max-w-5xl">
          {!data && isLoading ? (
            <MetricsSkeleton />
          ) : !data || !summary ? (
            <div className="flex h-64 flex-col items-center justify-center gap-4 text-center">
              <p className="text-muted-foreground">Metrics couldn't be loaded.</p>
              <Button variant="outline" className="cursor-pointer" onClick={fetchRuns}>Try again</Button>
            </div>
          ) : isEmpty ? (
            <div className="flex h-full min-h-64 flex-col items-center justify-center gap-4 text-center">
              <Activity className="size-8 text-muted-foreground" />
              <div className="space-y-1">
                <p className="text-lg font-medium">No runs yet</p>
                <p className="max-w-sm text-sm text-muted-foreground">
                  Every reply records how long each step took, what it searched, and what it cost. Send a message to see your first one.
                </p>
              </div>
              <Button asChild><Link to="/app/chat">Start a chat</Link></Button>
            </div>
          ) : (
            <div className="space-y-6 pb-6">
              <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
                <Kpi
                  label="Total runs"
                  value={summary.total_runs.toLocaleString()}
                  detail={`${summary.by_mode.pipeline.total_runs} pipeline, ${summary.by_mode.agentic.total_runs} agentic`}
                />
                <Kpi
                  label="P50 latency"
                  value={formatMs(summary.p50_total_ms)}
                  detail={`P95 ${formatMs(summary.p95_total_ms)}`}
                />
                <Kpi
                  label="P50 first token"
                  value={formatMs(summary.p50_ttft_ms)}
                  detail="Wait before text appears"
                />
                <Kpi
                  label="Retrieval retry rate"
                  value={percent(summary.retry_rate)}
                  detail="Runs that searched again"
                />
                <Kpi
                  label="Tokens"
                  value={compactNumber.format(summary.total_input_tokens + summary.total_output_tokens)}
                  detail={`${formatCost(summary.total_cost_usd)} estimated cost`}
                  className="col-span-2 lg:col-span-1"
                />
              </div>

              <div className="grid gap-4 lg:grid-cols-5">
                <ModeComparison byMode={summary.by_mode} />
                <IntentDistribution byIntent={summary.by_intent} total={summary.total_runs} />
              </div>

              <Card className={cn(CARD_CLASS, 'gap-0 overflow-hidden pb-0')}>
                <CardHeader className="px-4 pb-4 sm:px-6">
                  <CardTitle>Recent runs</CardTitle>
                  <CardDescription>
                    {summary.total_runs > data.runs.length
                      ? `Latest ${data.runs.length} of ${summary.total_runs.toLocaleString()}. Open one to see where the time went.`
                      : 'Open one to see where the time went.'}
                  </CardDescription>
                </CardHeader>
                {data.runs.map((run) => (
                  <div key={run.id}>
                    <Separator />
                    <RunRow run={run} onSelectMemory={inspector.inspectById} />
                  </div>
                ))}
              </Card>
            </div>
          )}
        </div>
      </div>
      <MemoryDialog open={inspector.open} onOpenChange={inspector.setOpen} memory={inspector.memory} fetchMemories={noop} />
    </div>
  )
}
