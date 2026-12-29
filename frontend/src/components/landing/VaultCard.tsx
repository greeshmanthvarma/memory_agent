import { ArrowLeftRight, Database, FileText } from 'lucide-react'
import { motion } from 'motion/react'
import BentoCard from '@/components/landing/BentoCard'
import Highlight from '@/components/landing/Highlight'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

const FILES = ['MEMORY.md', 'USER.md', 'STYLE.md', 'topics/food.md']
const OPEN_FILE = 'topics/food.md'

const BULLETS = ['Vegetarian', 'Allergic to peanuts', 'Drinks matcha daily']
/** The bullet being edited while the demo plays. */
const EDITED = BULLETS.length - 1

const GUARANTEES = ['ACID diff-sync', 'ETag 409 lock', 'Soft-archive']

export default function VaultCard({ className }: { className?: string }) {
  return (
    <BentoCard
      title="Two-tier Markdown memory vault"
      description="Read and edit your memory as plain Markdown files. Every bullet stays in sync with a row in Postgres."
      className={className}
    >
      {(isActive) => (
        <div className="flex flex-1 flex-col gap-4">
          <div className="grid flex-1 overflow-hidden rounded-lg border bg-background/40 sm:grid-cols-[9.5rem_1fr]">
            <ul aria-label="Memory files" className="flex flex-wrap gap-1 border-b p-2 sm:flex-col sm:border-r sm:border-b-0">
              {FILES.map((file) => (
                <li
                  key={file}
                  className={cn(
                    'flex items-center gap-2 rounded-md px-2 py-1.5 font-mono text-[11px]',
                    file === OPEN_FILE ? 'bg-accent text-accent-foreground' : 'text-muted-foreground',
                  )}
                >
                  <FileText className="size-3.5 shrink-0" />
                  {file}
                </li>
              ))}
            </ul>

            <div className="grid min-w-0 items-center gap-3 p-3 md:grid-cols-[1fr_auto_1.3fr] md:gap-3 md:p-4">
              <div className="min-w-0 font-mono text-xs leading-relaxed">
                <p className="px-1.5 pb-1 font-semibold"># Food</p>
                <ul>
                  {BULLETS.map((bullet, i) => (
                    <li key={bullet} className="relative rounded-md px-1.5 py-1">
                      {i === EDITED && <Highlight isActive={isActive} />}
                      <span className="text-muted-foreground">- </span>
                      {bullet}
                    </li>
                  ))}
                </ul>
              </div>

              <motion.span
                initial={false}
                animate={{ scale: isActive ? [1, 1.15, 1] : 1 }}
                transition={{ duration: 0.4, ease: 'easeInOut', delay: isActive ? 0.3 : 0 }}
                className="mx-auto flex size-7 items-center justify-center rounded-full border bg-background text-muted-foreground"
              >
                <ArrowLeftRight className="size-3.5 rotate-90 md:rotate-0" />
              </motion.span>

              <div className="min-w-0 text-xs">
                <p className="flex items-center gap-1.5 px-2 pb-1.5 text-muted-foreground">
                  <Database className="size-3.5" />
                  memories
                </p>
                <ul className="space-y-1">
                  {BULLETS.map((bullet, i) => (
                    <li key={bullet} className="relative flex items-center justify-between gap-2 rounded-md px-2 py-1">
                      {i === EDITED && <Highlight isActive={isActive} delay={0.55} />}
                      <span className="truncate">{bullet}</span>
                      <span className="shrink-0 text-muted-foreground">active</span>
                    </li>
                  ))}
                  <li className="relative flex items-center justify-between gap-2 rounded-md px-2 py-1 text-muted-foreground">
                    <span className="truncate line-through">Drinks espresso daily</span>
                    <span className="shrink-0">superseded</span>
                  </li>
                </ul>
              </div>
            </div>
          </div>

          <ul aria-label="Sync guarantees" className="flex flex-wrap gap-1.5">
            {GUARANTEES.map((guarantee) => (
              <li key={guarantee}><Badge variant="outline" className="font-normal">{guarantee}</Badge></li>
            ))}
          </ul>
        </div>
      )}
    </BentoCard>
  )
}
