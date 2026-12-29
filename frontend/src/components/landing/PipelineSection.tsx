import { useState, type PointerEvent } from 'react'
import {
  BookOpenText,
  Bot,
  BrainCog,
  MessageSquare,
  Reply,
  ScanSearch,
  Search,
  Sparkles,
  Workflow,
  Wrench,
  type LucideIcon,
} from 'lucide-react'
import { AnimatePresence, motion, type Variants } from 'motion/react'
import { EASE_OUT } from '@/components/landing/constants'
import SectionHeading from '@/components/landing/SectionHeading'
import { Badge } from '@/components/ui/badge'
import { Card } from '@/components/ui/card'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { cn } from '@/lib/utils'
import type { AgentMode } from '@/types'

interface FlowStep {
  icon: LucideIcon
  title: string
  short: string
  detail: string
  tools?: string[]
  async?: boolean
}

const REFLECTION_STEP: FlowStep = {
  icon: Sparkles,
  title: 'Async reflection',
  short: 'Memories and entities evolve in the background.',
  detail: 'After every turn, multi-action reflection enqueues atomic create, update, or merge jobs, resolves contradictions with reversible validity windows, and updates the knowledge graph in Postgres.',
  async: true,
}

const FLOWS: Record<AgentMode, { label: string; icon: LucideIcon; summary: string; steps: FlowStep[] }> = {
  pipeline: {
    label: 'Pipeline Mode',
    icon: Workflow,
    summary: 'A fixed sequence of steps, so every answer is predictable and easy to trace.',
    steps: [
      {
        icon: MessageSquare,
        title: 'Message received',
        short: 'Your message enters the custom async harness.',
        detail: 'A typed async harness loads working memory from MEMORY.md, compacts long conversations to stay within budget, and starts tracing the turn.',
      },
      {
        icon: BrainCog,
        title: 'Query analysis',
        short: 'Intent, query, and filters are extracted.',
        detail: 'GPT-6 Luna classifies intent as personal, ambiguous, or general knowledge and extracts structured time, category, and tag filters. General-knowledge turns skip straight to the response.',
      },
      {
        icon: Search,
        title: 'Hybrid & graph recall',
        short: 'Dense, BM25, reranking, and 2-hop graph search.',
        detail: 'PostgreSQL pgvector (HALFVEC HNSW) and BM25 are fused in one SQL RRF query, reranked by a Jina cross-encoder, scored by decay and importance, and expanded across a 2-hop temporal knowledge graph.',
      },
      {
        icon: ScanSearch,
        title: 'Retrieval evaluation',
        short: 'Results are scored. Low quality triggers a retry.',
        detail: 'The top reranker score is checked against a relevance threshold. Low scores or empty results loop back to query analysis with retry feedback, for up to 2 attempts.',
      },
      {
        icon: Reply,
        title: 'Streamed response',
        short: 'Tokens and Pipeline X-Ray stream over SSE.',
        detail: 'Recalled memories and pinned core context personalize the response, while Server-Sent Events expose every step, latency span, and clickable memory citation live in chat.',
      },
      REFLECTION_STEP,
    ],
  },
  agentic: {
    label: 'Agentic Mode',
    icon: Bot,
    summary: 'The model decides what to look up, and skips the search when it already knows.',
    steps: [
      {
        icon: BookOpenText,
        title: 'MEMORY.md loaded',
        short: 'Working memory is in context from the start.',
        detail: 'A compiled index of at most 1,000 tokens carries your core profile, standing instructions, recent events, and a list of topic files, so many questions need no search at all.',
      },
      {
        icon: BrainCog,
        title: 'Tool planning',
        short: 'The model picks the lookups it needs, if any.',
        detail: 'The model answers directly when working memory covers the question. Otherwise it plans targeted lookups inside a loop with a fixed step limit and a timeout on every step.',
      },
      {
        icon: Wrench,
        title: 'Parallel tool calls',
        short: 'Independent lookups run at the same time.',
        detail: 'Read a whole topic file, run hybrid and graph search, or trace how a fact changed over time. Results return to the model, which can answer or look further.',
        tools: ['read_memory_file', 'search_memories', 'get_memory_history'],
      },
      {
        icon: Reply,
        title: 'Streamed response',
        short: 'The answer and every tool call stream over SSE.',
        detail: 'Recalled facts are woven into the reply, and Pipeline X-Ray lists each tool call with its arguments, result count, and timing next to the memories it found.',
      },
      REFLECTION_STEP,
    ],
  },
}

const MODES: AgentMode[] = ['pipeline', 'agentic']

const itemVariants: Variants = {
  hidden: { opacity: 0, y: 12 },
  shown: (i: number) => ({ opacity: 1, y: 0, transition: { duration: 0.4, ease: EASE_OUT, delay: i * 0.1 } }),
}
const iconVariants: Variants = {
  hidden: { scale: 0.85 },
  shown: (i: number) => ({ scale: 1, transition: { duration: 0.4, ease: EASE_OUT, delay: i * 0.1 } }),
}
const railVariants: Variants = {
  hidden: { scaleY: 0 },
  shown: (i: number) => ({ scaleY: 1, transition: { duration: 0.4, ease: EASE_OUT, delay: 0.15 + i * 0.1 } }),
}
const lineVariants: Variants = {
  hidden: { scaleX: 0 },
  shown: (i: number) => ({ scaleX: 1, transition: { duration: 0.4, ease: EASE_OUT, delay: 0.15 + i * 0.1 } }),
}

/** Matches the `lg` breakpoint, where the steps sit side by side above a shared detail panel. */
function isHorizontal() {
  return window.matchMedia('(min-width: 1024px)').matches
}

function StepFlow({ steps }: { steps: FlowStep[] }) {
  const [openStep, setOpenStep] = useState<number | null>(0)
  const panelStep = openStep ?? 0

  function handlePointerEnter(event: PointerEvent, i: number) {
    // Stacked steps expand in place, so opening them on hover would move the list under the cursor.
    if (event.pointerType === 'mouse' && isHorizontal()) setOpenStep(i)
  }

  function handleClick(i: number) {
    setOpenStep((current) => (current === i && !isHorizontal() ? null : i))
  }

  return (
    <>
      <motion.ol
        initial="hidden"
        whileInView="shown"
        viewport={{ once: true, amount: 0.15 }}
        className="mx-auto flex max-w-md flex-col lg:max-w-none lg:flex-row"
      >
        {steps.map((step, i) => {
          const isOpen = openStep === i
          const isLast = i === steps.length - 1
          return (
            <motion.li key={step.title} custom={i} variants={itemVariants} className="relative min-w-0 lg:flex-1">
              {!isLast && (
                <>
                  <motion.span
                    aria-hidden="true"
                    custom={i}
                    variants={railVariants}
                    className="absolute top-10 bottom-0 left-5 w-px origin-top bg-foreground/15 lg:hidden"
                  />
                  <motion.span
                    aria-hidden="true"
                    custom={i}
                    variants={lineVariants}
                    className="absolute top-5 left-[calc(50%+1.75rem)] hidden h-px w-[calc(100%-3.5rem)] origin-left bg-foreground/15 lg:block"
                  />
                </>
              )}
              <button
                type="button"
                aria-expanded={isOpen}
                onPointerEnter={(event) => handlePointerEnter(event, i)}
                onClick={() => handleClick(i)}
                className={cn(
                  'group flex w-full cursor-pointer items-start gap-4 rounded-lg text-left outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 lg:flex-col lg:items-center lg:gap-3 lg:pb-0 lg:text-center',
                  !isLast && 'pb-7',
                )}
              >
                <motion.span custom={i} variants={iconVariants} className="shrink-0">
                  <span
                    className={cn(
                      'flex size-10 items-center justify-center rounded-full border bg-background transition-[color,background-color,border-color] duration-200',
                      isOpen
                        ? 'border-foreground bg-foreground text-background'
                        : 'border-foreground/20 text-foreground group-hover:border-foreground/50',
                    )}
                  >
                    <step.icon className="size-4" />
                  </span>
                </motion.span>
                <span className="block min-w-0 flex-1 pt-1 lg:px-2 lg:pt-0">
                  <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-semibold lg:justify-center lg:text-[13px]">
                    {step.title}
                    {step.async && (
                      <Badge variant="outline" className="h-4 px-1.5 text-[10px] font-normal text-muted-foreground">
                        async
                      </Badge>
                    )}
                  </span>
                  <span className="mt-1 block text-xs leading-relaxed text-pretty text-muted-foreground">{step.short}</span>
                  {step.tools && (
                    <span className="mt-2 flex flex-wrap gap-1 lg:flex-col lg:items-center">
                      {step.tools.map((tool) => (
                        <Badge key={tool} variant="secondary" className="font-mono text-[10px] font-normal">
                          {tool}
                        </Badge>
                      ))}
                    </span>
                  )}
                  <AnimatePresence initial={false}>
                    {isOpen && (
                      <motion.span
                        initial={{ opacity: 0, height: 0 }}
                        animate={{ opacity: 1, height: 'auto' }}
                        exit={{ opacity: 0, height: 0 }}
                        transition={{ duration: 0.25, ease: EASE_OUT }}
                        className="block overflow-hidden lg:hidden"
                      >
                        <span className="mt-2 block border-l-2 pl-3 text-xs leading-relaxed text-pretty text-foreground/80">
                          {step.detail}
                        </span>
                      </motion.span>
                    )}
                  </AnimatePresence>
                </span>
              </button>
            </motion.li>
          )
        })}
      </motion.ol>

      <Card className="mt-8 hidden min-h-24 justify-center bg-card/60 px-6 py-4 backdrop-blur-xl lg:flex">
        <AnimatePresence mode="wait" initial={false}>
          <motion.p
            key={panelStep}
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.15, ease: EASE_OUT }}
            className="mx-auto max-w-3xl text-center text-sm leading-relaxed text-pretty text-foreground/80"
          >
            {steps[panelStep].detail}
          </motion.p>
        </AnimatePresence>
      </Card>
    </>
  )
}

export default function PipelineSection() {
  const [mode, setMode] = useState<AgentMode>('pipeline')

  return (
    <section aria-labelledby="pipeline-heading" className="relative z-10 mx-auto mt-24 w-full max-w-6xl px-4 md:mt-32">
      <Tabs value={mode} onValueChange={(value) => setMode(value as AgentMode)} className="gap-10">
        <div className="flex flex-col items-center gap-4">
          <SectionHeading id="pipeline-heading">When you send a message</SectionHeading>
          <TabsList aria-label="Agent mode">
            {MODES.map((value) => {
              const { label, icon: Icon } = FLOWS[value]
              return (
                <TabsTrigger key={value} value={value} className="cursor-pointer px-3">
                  <Icon className="size-3.5" />
                  {label}
                </TabsTrigger>
              )
            })}
          </TabsList>
          <p className="max-w-md text-center text-sm text-balance text-muted-foreground">{FLOWS[mode].summary}</p>
        </div>
        {MODES.map((value) => (
          <TabsContent key={value} value={value}>
            <StepFlow steps={FLOWS[value].steps} />
          </TabsContent>
        ))}
      </Tabs>
    </section>
  )
}
