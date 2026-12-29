import { useState, type CSSProperties } from 'react'
import { ExternalLinkIcon } from 'lucide-react'
import { motion } from 'motion/react'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { useAuth } from '@/AuthContext'
import ThemeToggle from '@/components/ThemeToggle'
import { DEMO_OFFLINE } from '@/components/landing/constants'
import MemoryBubble from '@/components/memory/MemoryBubble'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import type { Memory } from '@/types'

interface BubbleStub {
  id: string
  content: string
  style: CSSProperties
}

const BUBBLES: BubbleStub[] = [
  { id: 'landing-l-1', content: 'Prefers dark mode for coding', style: { top: '20%', left: '8%' } },
  { id: 'landing-l-2', content: 'Meeting with Alex on Thursday', style: { top: '55%', left: '3%' } },
  { id: 'landing-l-3', content: 'Birthday is in March', style: { top: '75%', left: '12%' } },
  { id: 'landing-r-1', content: 'Working on a memory agent project', style: { top: '30%', right: '8%' } },
  { id: 'landing-r-2', content: 'Likes coffee in the morning', style: { top: '50%', right: '4%' } },
  { id: 'landing-r-3', content: 'Traveling to Paris next month', style: { top: '78%', right: '10%' } },
]

function stubToMemory(b: BubbleStub): Memory {
  return {
    id: b.id, content: b.content, summary_long: null,
    memory_type: 'implicit', kind: 'semantic', memory_category: null, source: 'chat',
    conversation_id: null, user_id: '', importance_score: 5, confidence: 1, access_count: 0,
    tags: [], valid_from: '', valid_to: null, superseded_by_id: null, superseded_at: null,
    last_accessed_at: null, created_at: '', updated_at: '',
  }
}

const NAV_BUTTON_CLASS = 'h-8 px-2 text-xs sm:h-9 sm:px-4 sm:text-sm'

export default function Hero() {
  const { refreshUser } = useAuth()
  const navigate = useNavigate()
  const [isDemoLoading, setIsDemoLoading] = useState(false)

  async function handleTryDemo() {
    setIsDemoLoading(true)
    try {
      const response = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ identifier: 'Demo', password: 'demo1234' }),
        credentials: 'include',
      })
      if (response.ok) {
        await refreshUser()
        toast.success('Demo loaded. Explore the app.')
        navigate('/app/chat')
      } else {
        toast.error("Couldn't load demo. The database might be napping (free tier :( ). Give it a few seconds and try again!")
      }
    } catch {
      toast.error("Couldn't connect. Check your connection, or wait a moment. Server might be waking up (free tier :( ). Try again!")
    } finally {
      setIsDemoLoading(false)
    }
  }

  return (
    <section className="relative z-10 flex min-h-svh w-full flex-col items-center justify-center p-6 md:p-10">
      <motion.div
        initial={{ opacity: 0, filter: 'blur(10px)' }}
        animate={{ opacity: 1, filter: 'blur(0px)' }}
        transition={{ duration: 0.3, ease: 'easeInOut', delay: 0.5 }}
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 z-[1] hidden opacity-70 lg:block"
      >
        {BUBBLES.map((bubble) => (
          <div key={bubble.id} className="absolute" style={bubble.style}>
            <MemoryBubble memory={stubToMemory(bubble)} onClick={() => {}} />
          </div>
        ))}
      </motion.div>

      <motion.header
        initial={{ opacity: 0, filter: 'blur(10px)' }}
        animate={{ opacity: 1, filter: 'blur(0px)' }}
        transition={{ duration: 0.3, ease: 'easeInOut', delay: 0.5 }}
        className={cn(
          'absolute z-20 flex w-full min-w-0 items-center justify-between gap-1.5 px-3 sm:gap-2 sm:px-8',
          DEMO_OFFLINE ? 'top-12' : 'top-3 sm:top-4',
        )}
      >
        <div className="flex min-w-0 shrink items-center gap-2">
          <img src="/logo.svg" alt="" className="h-6 w-6 shrink-0 dark:invert" />
          <p className="truncate text-base font-bold text-neutral-700 max-[359px]:sr-only sm:text-2xl dark:text-white">Coherence</p>
        </div>
        <nav aria-label="Main" className="flex shrink-0 items-center gap-1 sm:gap-2">
          {!DEMO_OFFLINE && (
            <>
              <Button asChild size="sm" className={NAV_BUTTON_CLASS}>
                <Link to="/register">Get started</Link>
              </Button>
              <Button asChild size="sm" variant="outline" className={NAV_BUTTON_CLASS}>
                <Link to="/login">Sign in</Link>
              </Button>
            </>
          )}
          <Button asChild size="sm" variant="outline" className={NAV_BUTTON_CLASS}>
            <a
              href="https://github.com/greeshmanthvarma/memory_agent"
              target="_blank"
              rel="noopener noreferrer"
              aria-label="GitHub"
            >
              <span className="sm:hidden">Git</span>
              <span className="hidden sm:inline">GitHub</span>
              <ExternalLinkIcon className="hidden sm:block" />
            </a>
          </Button>
          <ThemeToggle />
        </nav>
      </motion.header>

      <motion.div
        initial={{ opacity: 0, y: 24, filter: 'blur(4px)' }}
        animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
        transition={{ duration: 0.5, ease: 'easeOut', delay: 0.3 }}
        className="relative z-10 mx-auto flex w-full max-w-6xl flex-col items-center gap-3 sm:px-4"
      >
        <h1 className="mx-auto max-w-4xl text-center text-2xl leading-tight max-[359px]:text-xl font-bold tracking-tight text-balance text-neutral-700 md:text-4xl lg:text-5xl dark:text-white">
          An AI that{' '}
          <span className="relative inline-block px-2">
            <motion.span
              className="absolute inset-0 rounded-md bg-indigo-500/30 dark:bg-green-500/20"
              initial={{ scaleX: 0 }}
              animate={{ scaleX: 1 }}
              transition={{ duration: 0.6, ease: 'easeInOut', delay: 1 }}
              style={{ transformOrigin: 'left' }}
            />
            <span className="relative z-10 font-extrabold text-foreground">remembers and adapts</span>
          </span>{' '}
          across conversations.
        </h1>
        <p className="mx-auto max-w-2xl text-center text-sm leading-relaxed text-pretty text-neutral-600 sm:text-base dark:text-neutral-400">
          Two-tier Markdown and PostgreSQL <code className="font-mono text-[0.9em]">pgvector</code> memory, a 2-hop
          temporal knowledge graph, and Remote MCP for every agent you use.
        </p>
        {!DEMO_OFFLINE && (
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                size="lg"
                variant="outline"
                className="mt-3 cursor-pointer text-sm sm:text-base"
                onClick={handleTryDemo}
                disabled={isDemoLoading}
              >
                {isDemoLoading ? 'Loading...' : 'Try demo'}
              </Button>
            </TooltipTrigger>
            <TooltipContent>
              <p>If it doesn&apos;t load, try again. The database may be waking up.</p>
            </TooltipContent>
          </Tooltip>
        )}
      </motion.div>
    </section>
  )
}
