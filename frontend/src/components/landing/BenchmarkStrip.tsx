import { motion } from 'motion/react'
import { EASE_OUT } from '@/components/landing/constants'
import { Badge } from '@/components/ui/badge'
import { Card } from '@/components/ui/card'

const RESULTS = [
  { value: '98.4%', label: 'Recall@5', detail: 'pgvector + BM25 RRF + 2-hop graph across 410 memories' },
  { value: '+16.7%', label: 'Multi-hop lift', detail: '70.0% → 86.7% Recall@5 via recursive-CTE graph hops' },
  { value: '0.0%', label: 'Stale leak rate', detail: 'Zero superseded facts leaked across 35+ versioned chains' },
  { value: '10.3ms', label: 'P95 DB retrieval', detail: 'Hybrid RRF + decay scoring + 2-hop graph in Postgres' },
]

const MotionCard = motion.create(Card)

export default function BenchmarkStrip() {
  return (
    <section aria-labelledby="benchmark-heading" className="relative z-10 mx-auto w-full max-w-6xl px-4">
      <MotionCard
        initial={{ opacity: 0, y: 16 }}
        whileInView={{ opacity: 1, y: 0 }}
        viewport={{ once: true, amount: 0.2 }}
        transition={{ duration: 0.5, ease: EASE_OUT }}
        className="gap-0 overflow-hidden bg-card/60 py-0 backdrop-blur-xl"
      >
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b px-5 py-3">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <h2 id="benchmark-heading" className="text-sm font-medium">Live benchmark</h2>
            <Badge variant="outline" className="font-mono text-[10px] font-normal">COHERENCE_BENCH_V2</Badge>
          </div>
          <p className="text-xs text-muted-foreground">410 memories · 100 queries · OpenAI embeddings + PostgreSQL 16</p>
        </div>
        {/* The 1px gaps show the border colour through, which draws the dividers at every column count. */}
        <dl className="grid grid-cols-2 gap-px bg-border lg:grid-cols-4">
          {RESULTS.map((result) => (
            <div key={result.label} className="flex flex-col gap-1 bg-card/90 px-5 py-5">
              <dt className="order-2 text-sm font-medium">{result.label}</dt>
              <dd className="order-1 text-2xl font-semibold tracking-tight tabular-nums sm:text-3xl">{result.value}</dd>
              <dd className="order-3 text-xs leading-relaxed text-pretty text-muted-foreground">{result.detail}</dd>
            </div>
          ))}
        </dl>
      </MotionCard>
    </section>
  )
}
