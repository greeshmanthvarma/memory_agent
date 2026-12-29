import { useEffect } from 'react'
import { Info } from 'lucide-react'
import { MotionConfig } from 'motion/react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '@/AuthContext'
import { useTheme } from '@/ThemeContext'
import AnimatedPulse from '@/components/animatedPulse'
import BenchmarkStrip from '@/components/landing/BenchmarkStrip'
import BentoShowcase from '@/components/landing/BentoShowcase'
import Hero from '@/components/landing/Hero'
import PipelineSection from '@/components/landing/PipelineSection'
import { DEMO_OFFLINE } from '@/components/landing/constants'

export default function LandingPage() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const { theme } = useTheme()

  useEffect(() => {
    if (user) navigate('/app/chat')
  }, [user, navigate])

  return (
    <MotionConfig reducedMotion="user">
      <div className="relative flex min-h-svh w-full flex-col overflow-x-clip bg-background">
        {DEMO_OFFLINE && (
          <div className="fixed inset-x-0 top-0 z-50 flex items-center justify-center gap-2 border-b border-amber-500/20 bg-amber-500/10 px-4 py-2.5 text-center text-xs text-amber-950 backdrop-blur-md sm:text-sm dark:bg-amber-500/15 dark:text-amber-100">
            <Info className="size-4 shrink-0" aria-hidden="true" />
            <span>Backend offline. This page is a UI showcase only.</span>
          </div>
        )}
        <div className="pointer-events-none fixed inset-0 z-0 size-full">
          <AnimatedPulse theme={theme} />
        </div>
        <main className="flex flex-col">
          <Hero />
          <BenchmarkStrip />
          <PipelineSection />
          <BentoShowcase />
        </main>
        <footer className="relative z-10 w-full border-t py-8">
          <div className="mx-auto flex w-full max-w-7xl flex-col items-center gap-2 px-4 text-center">
            <p className="text-sm text-muted-foreground">Built with React · FastAPI · PostgreSQL + pgvector · OpenAI · MCP</p>
            <p className="text-xs text-muted-foreground">© {new Date().getFullYear()} Greeshmanth Varma · Portfolio project</p>
          </div>
        </footer>
      </div>
    </MotionConfig>
  )
}
