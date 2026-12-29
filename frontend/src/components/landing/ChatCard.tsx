import { ChevronDown } from 'lucide-react'
import { motion, type Transition } from 'motion/react'
import BentoCard from '@/components/landing/BentoCard'
import { EASE_OUT } from '@/components/landing/constants'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

const REPLY_WORDS =
  "Since you enjoy hiking, start Saturday with a morning walk along the coast at Lands End. Pack a layer, since the fog can hang around until late morning. You're close enough to be back in the city by noon, so finish with a long vegetarian lunch in the Mission."
    .split(' ')
const WORD_DELAY = 0.03
const REPLY_DURATION = REPLY_WORDS.length * WORD_DELAY
const TRACE_DELAY = 0.15

/** Bars are positioned in percent of the turn; colours match the X-Ray waterfall in chat. */
const TRACE = [
  { label: 'Analyze query', start: 0, width: 18, color: 'bg-chart-1' },
  { label: 'Retrieve memories', start: 18, width: 22, color: 'bg-chart-2' },
  { label: 'Evaluate results', start: 40, width: 8, color: 'bg-chart-4' },
  { label: 'Respond', start: 48, width: 52, color: 'bg-chart-3' },
]

const CITATIONS = [
  { content: 'Lives in San Francisco', score: '0.94' },
  { content: 'Vegetarian', score: '0.91' },
  { content: 'Enjoys hiking', score: '0.88' },
]

/** The last bar grows for as long as the reply is still streaming. */
function traceTransition(i: number): Transition {
  const delay = i * TRACE_DELAY
  return i === TRACE.length - 1
    ? { duration: REPLY_DURATION - delay, ease: 'linear', delay }
    : { duration: 0.35, ease: EASE_OUT, delay }
}

/** Fades in from nothing after `delay` while playing, and is simply visible otherwise. */
function replay(isActive: boolean, delay: number) {
  return {
    className: isActive ? 'animate-in fade-in fill-mode-both duration-200' : undefined,
    style: isActive ? { animationDelay: `${delay}s` } : undefined,
  }
}

export default function ChatCard({ className }: { className?: string }) {
  return (
    <BentoCard
      title="Chat with context"
      description="Replies draw on what Coherence remembers, and show you exactly which memories they used."
      className={className}
    >
      {(isActive) => {
        const citations = replay(isActive, REPLY_DURATION + 0.1)
        return (
          <div className="flex flex-1 flex-col gap-4">
            <p className="ml-auto w-fit rounded-3xl bg-primary/10 px-4 py-2 text-sm">What should I do this weekend?</p>

            <p className="text-sm leading-relaxed">
              {REPLY_WORDS.map((word, i) => (
                <span key={i} {...replay(isActive, i * WORD_DELAY)}>{word} </span>
              ))}
            </p>

            <div className="mt-auto flex flex-col gap-3">
              <div className="flex w-fit max-w-full items-center gap-1.5 rounded-2xl border bg-background/40 py-1 pr-2 pl-1.5 text-[11px] text-muted-foreground">
                <div className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-1">
                  <Badge variant="secondary" className="text-[11px]">Pipeline</Badge>
                  <Badge variant="outline" className="text-[11px]">Personal</Badge>
                  <span>3 memories</span>
                  <span className="tabular-nums">First token 210ms</span>
                </div>
                <ChevronDown className="size-3.5 shrink-0 rotate-180" />
              </div>

              <div className="space-y-2 rounded-xl border bg-background/40 p-3">
                {TRACE.map((step, i) => (
                  <div key={step.label} className="grid grid-cols-[7.5rem_1fr] items-center gap-3 text-xs">
                    <span className="truncate text-muted-foreground">{step.label}</span>
                    <span className="relative h-1.5 rounded-full bg-muted">
                      <motion.span
                        initial={false}
                        animate={{ scaleX: isActive ? [0, 1] : 1 }}
                        transition={isActive ? traceTransition(i) : { duration: 0 }}
                        className={cn('absolute inset-y-0 origin-left rounded-full', step.color)}
                        style={{ left: `${step.start}%`, width: `${step.width}%` }}
                      />
                    </span>
                  </div>
                ))}
              </div>

              <ul aria-label="Memories used" className={cn('flex flex-wrap gap-1.5', citations.className)} style={citations.style}>
                {CITATIONS.map((citation) => (
                  <li key={citation.content} className="max-w-full">
                    <Badge variant="outline" className="h-7 max-w-full bg-background/60 px-2.5 font-normal">
                      <span className="truncate">{citation.content}</span>
                      <span className="text-muted-foreground tabular-nums">{citation.score}</span>
                    </Badge>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        )
      }}
    </BentoCard>
  )
}
