import { GitMerge, Pencil, Plus, Undo2, type LucideIcon } from 'lucide-react'
import BentoCard from '@/components/landing/BentoCard'
import Highlight from '@/components/landing/Highlight'
import { Badge } from '@/components/ui/badge'
import { Separator } from '@/components/ui/separator'
import { cn } from '@/lib/utils'

interface Mutation {
  label: string
  icon: LucideIcon
  beforeLabel: string
  before: string[]
  after: string
}

const MUTATIONS: Mutation[] = [
  {
    label: 'Created',
    icon: Plus,
    beforeLabel: 'You said',
    before: ['“Just give me the short version, I hate long explanations.”'],
    after: 'Prefers concise answers over long explanations.',
  },
  {
    label: 'Updated',
    icon: Pencil,
    beforeLabel: 'Before',
    before: ['Enjoys hiking on weekends.'],
    after: 'Enjoys hiking. Recently tried trail running.',
  },
  {
    label: 'Merged',
    icon: GitMerge,
    beforeLabel: 'Before',
    before: ['Works in ML.', 'Interested in NLP.'],
    after: 'Works in ML, currently focused on NLP and RAG systems.',
  },
]

export default function EvolutionCard({ className }: { className?: string }) {
  return (
    <BentoCard
      title="Memories evolve automatically"
      description="After every response, a reflection model creates, updates, or merges memories in the background."
      className={className}
    >
      {(isActive) => (
        <div className="flex flex-1 flex-col gap-3">
          <ul className="grid flex-1 gap-3 sm:grid-cols-3">
            {MUTATIONS.map((mutation, i) => (
              <li key={mutation.label} className="flex min-w-0 flex-col gap-2 rounded-lg border bg-background/40 p-3 text-xs leading-relaxed">
                <p className="flex items-center gap-1.5 text-sm font-medium">
                  <mutation.icon className="size-3.5 text-muted-foreground" />
                  {mutation.label}
                </p>
                <div className="text-muted-foreground">
                  <p className="sr-only">{mutation.beforeLabel}</p>
                  {mutation.before.map((line) => (
                    <p key={line} className={cn(mutation.beforeLabel === 'Before' && 'line-through')}>{line}</p>
                  ))}
                </div>
                <Separator className="mt-auto" />
                <div className="relative -mx-1.5 rounded-md px-1.5 py-1 sm:min-h-12">
                  <Highlight isActive={isActive} delay={i * 0.15} />
                  <p className="sr-only">After</p>
                  <p>{mutation.after}</p>
                </div>
              </li>
            ))}
          </ul>

          <div className="relative flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-lg border bg-background/40 px-3 py-2.5">
            <Highlight isActive={isActive} delay={0.6} />
            <p className="min-w-0 flex-1 basis-64 text-xs leading-relaxed text-pretty text-muted-foreground">
              <span className="font-medium text-foreground">Nothing is overwritten.</span> Bi-temporal{' '}
              <code className="font-mono text-foreground">valid_to</code> windows close the old fact and keep its history.
            </p>
            <Badge variant="secondary" className="h-6">
              <Undo2 />
              1-click ACID Undo
            </Badge>
          </div>
        </div>
      )}
    </BentoCard>
  )
}
