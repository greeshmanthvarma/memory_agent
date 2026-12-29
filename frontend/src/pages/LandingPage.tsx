import { useEffect, useState, useRef, useLayoutEffect } from 'react'
import { useAuth } from '@/AuthContext'
import { useNavigate } from 'react-router-dom'
import { motion } from 'motion/react'
import { useTheme } from '@/ThemeContext'
import { Sun, Moon, MousePointer, PanelRight, SquarePen, Bubbles, Info } from "lucide-react"
import AnimatedPulse from '@/components/animatedPulse'
import BenchmarkStrip from '@/components/landing/BenchmarkStrip'
import Hero from '@/components/landing/Hero'
import PipelineSection from '@/components/landing/PipelineSection'
import { DEMO_OFFLINE } from '@/components/landing/constants'

const MUTATION_CARDS = [
  {
    label: 'Created',
    before: 'Just give me the short version, I hate long explanations.',
    after: 'Prefers concise answers over long explanations.',
  },
  {
    label: 'Updated',
    before: 'Enjoys hiking on weekends.',
    after: 'Enjoys hiking. Recently tried trail running.',
  },
  {
    label: 'Merged',
    before: ['Works in ML.', 'Interested in NLP.'] as string | string[],
    after: 'Works in ML, currently focused on NLP and RAG systems.',
  },
]

export default function LandingPage() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const [isChatHovered, setIsChatHovered] = useState(false)
  const [isSummaryHovered, setIsSummaryHovered] = useState(false)
  const [isReflectionHovered, setIsReflectionHovered] = useState(false)
  const [position, setPosition] = useState({ x: 0, y: 0 })
  const pageRef = useRef<HTMLDivElement>(null)
  const summarizeConversationRef = useRef<HTMLDivElement>(null)
  const summaryOverlayRef = useRef<HTMLDivElement>(null)
  const summaryChatRef = useRef<HTMLDivElement>(null)
  const { theme } = useTheme()
  const CURSOR_SIZE = 16

  useEffect(() => {
    if (user) navigate('/app/chat')
  }, [user, navigate])

  const [cursorStart, setCursorStart] = useState({ x: 0, y: 0 })
  useLayoutEffect(() => {
    if (!isSummaryHovered || !summarizeConversationRef.current || !summaryOverlayRef.current || !summaryChatRef.current) return
    const measure = () => {
      const overlay = summaryOverlayRef.current
      const button = summarizeConversationRef.current
      const chatDiv = summaryChatRef.current
      if (!overlay || !button || !chatDiv) return
      const overlayRect = overlay.getBoundingClientRect()
      const buttonRect = button.getBoundingClientRect()
      const chatRect = chatDiv.getBoundingClientRect()
      const centerX = (chatRect.left - overlayRect.left) + (chatRect.width / 2) - (CURSOR_SIZE / 2)
      const centerY = (chatRect.top - overlayRect.top) + (chatRect.height / 2) - (CURSOR_SIZE / 2)
      setCursorStart({ x: centerX, y: centerY })
      setPosition({
        x: (buttonRect.left - overlayRect.left) + (buttonRect.width / 2) - (CURSOR_SIZE / 2),
        y: (buttonRect.top - overlayRect.top) + (buttonRect.height / 2) - (CURSOR_SIZE / 2),
      })
    }
    measure()
    const t = requestAnimationFrame(measure)
    return () => cancelAnimationFrame(t)
  }, [isSummaryHovered])

  const responseContainer = {
    hidden: {},
    show: { transition: { staggerChildren: 0.03 } }
  }

  const responseItem = {
    hidden: { opacity: 0 },
    show: { opacity: 1 }
  }

  const responseText = "Since you enjoy hiking, this weekend could be a great opportunity to hit the trails! Whether it's a well-known spot or a new path you've been wanting to explore, being in nature can be really refreshing. If you're looking for something else, maybe consider grabbing a coffee at your favorite café..."

  return (
    <div ref={pageRef} className="min-h-svh w-full bg-background relative flex flex-col overflow-y-auto">
      {DEMO_OFFLINE && (
        <div className="fixed top-0 inset-x-0 z-50 flex items-center justify-center gap-2 px-4 py-2.5 text-xs sm:text-sm text-center bg-amber-500/10 dark:bg-amber-500/15 border-b border-amber-500/20 backdrop-blur-md text-amber-950 dark:text-amber-100">
          <Info className="w-4 h-4 shrink-0" aria-hidden="true" />
          <span>
            Backend offline. This page is a UI showcase only.
          </span>
        </div>
      )}
      <div className="fixed size-full inset-0 z-0 pointer-events-none">
        <AnimatedPulse theme={theme} />
      </div>
      <Hero />
      <BenchmarkStrip />
      <PipelineSection />
      <section className="w-full max-w-7xl mx-auto px-4 mt-24 md:mt-32 mb-24 md:mb-32 relative z-10">
        <div className="grid grid-cols-1 md:grid-cols-3 md:grid-rows-[12rem_18rem] gap-2 min-w-0">
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, amount: 0, root: pageRef }}
            transition={{ duration: 0.4, ease: 'easeOut', delay: 0.05 }}
            className="w-full min-w-0 min-h-[26rem] md:row-span-2 md:min-w-[12rem] md:w-[24rem] md:min-h-0 flex flex-col items-center justify-center overflow-hidden backdrop-blur-xl border border-gray-200/30 dark:border-white/10 rounded-xl shadow-[0_1px_1px_rgba(0,0,0,0.05),0_4px_6px_rgba(34,42,53,0.04),0_24px_68px_rgba(47,48,55,0.05),0_2px_3px_rgba(0,0,0,0.04)] dark:shadow-[0_1px_1px_rgba(255,255,255,0.04),0_4px_6px_rgba(230,230,230,0.03),0_24px_68px_rgba(220,220,220,0.04),0_2px_3px_rgba(255,255,255,0.03)]"
            onMouseEnter={() => setIsChatHovered(true)}
            onMouseLeave={() => setIsChatHovered(false)}
          >
            <motion.div
              animate={{ opacity: isChatHovered ? 0.5 : 1, filter: isChatHovered ? 'blur(2px)' : 'blur(0px)' }}
              transition={{ duration: 0.3, ease: 'easeInOut' }}
              className="w-full min-w-0 px-3"
            >
              <p className="text-xl sm:text-2xl font-bold text-center line-clamp-2 mb-2 mt-6 break-words">Chat with context</p>
              <p className="text-sm text-muted-foreground text-center mb-4 px-1 break-words">The AI uses your memories to personalize responses.</p>
            </motion.div>
            <div className="flex-1 w-full min-w-0 mt-6 sm:mt-10 flex flex-col gap-4 px-2 pb-4">
              <motion.div className="flex justify-end w-full min-w-0" animate={{ y: isChatHovered ? -8 : 0 }} transition={{ duration: 0.3, ease: 'easeInOut' }}>
                <div className="bg-primary/10 text-foreground px-3 sm:px-4 py-2 mr-1 sm:mr-2 rounded-full max-w-full">
                  <p className="text-sm break-words">What should I do this weekend?</p>
                </div>
              </motion.div>
              <motion.div
                initial="hidden"
                animate={isChatHovered ? "show" : "hidden"}
                variants={responseContainer}
                className="flex flex-wrap justify-start w-full min-w-0 max-w-full ml-2 sm:ml-4 pr-2 gap-y-0.5"
              >
                {responseText.split(' ').map((word, index) => (
                  <motion.span key={index} className="text-sm break-words" variants={responseItem} style={{ marginRight: '0.25em' }}>{word}</motion.span>
                ))}
              </motion.div>
            </div>
          </motion.div>
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, amount: 0, root: pageRef }}
            transition={{ duration: 0.4, ease: 'easeOut', delay: 0.13 }}
            onMouseEnter={() => setIsSummaryHovered(true)}
            onMouseLeave={() => setIsSummaryHovered(false)}
            className="md:col-span-2 relative flex items-center justify-center min-h-[12rem] md:h-[12rem] w-full border border-gray-200/30 dark:border-white/10 rounded-xl shadow-[0_1px_1px_rgba(0,0,0,0.05),0_4px_6px_rgba(34,42,53,0.04),0_24px_68px_rgba(47,48,55,0.05),0_2px_3px_rgba(0,0,0,0.04)] dark:shadow-[0_1px_1px_rgba(255,255,255,0.04),0_4px_6px_rgba(230,230,230,0.03),0_24px_68px_rgba(220,220,220,0.04),0_2px_3px_rgba(255,255,255,0.03)]"
          >
            <motion.p
              initial={{ opacity: 1, filter: 'blur(0px)' }}
              animate={{ opacity: isSummaryHovered ? 0.2 : 1, filter: isSummaryHovered ? 'blur(2px)' : 'blur(0px)' }}
              transition={{ duration: 0.3, ease: 'easeInOut' }}
              className="text-2xl font-bold text-center"
            >
              Create memories from Conversations
            </motion.p>
            <motion.div
              initial={{ opacity: 0.2, filter: 'blur(2px)' }}
              animate={{ opacity: isSummaryHovered ? 1 : 0, filter: isSummaryHovered ? 'blur(0px)' : 'blur(10px)' }}
              transition={{ duration: 0.3, ease: 'easeInOut' }}
              className="absolute inset-0 flex pointer-events-none"
            >
              <div ref={summaryOverlayRef} className="absolute inset-0 flex">
                {isSummaryHovered && (cursorStart.x > 0 || cursorStart.y > 0) && (
                  <motion.div
                    key={`cursor-${cursorStart.x}-${cursorStart.y}`}
                    initial={{ left: cursorStart.x, top: cursorStart.y, scale: 1 }}
                    animate={{ left: position.x, top: position.y, scale: [1, 0.85, 1] }}
                    transition={{
                      left: { duration: 0.75, delay: 0.3, ease: 'easeInOut' },
                      top: { duration: 0.75, delay: 0.3, ease: 'easeInOut' },
                      scale: { duration: 0.3, delay: 1.05, ease: 'easeOut' },
                    }}
                    className="absolute z-10 w-4 h-4 text-foreground origin-center"
                  >
                    <MousePointer className="w-4 h-4" stroke="currentColor" />
                  </motion.div>
                )}
                <div className="flex flex-col w-[3rem] border-r gap-y-8 pt-6">
                  <div className="flex flex-col items-center justify-center gap-2 mb-2">
                    <PanelRight className="w-4 h-4" />
                  </div>
                  <div className="flex flex-col items-center justify-center gap-y-6">
                    <SquarePen className="w-4 h-4" />
                    <Bubbles className="w-4 h-4" />
                  </div>
                </div>
                <div ref={summaryChatRef} className="flex flex-1 flex-col">
                  <div className="flex h-[3.5rem] border-b relative items-center justify-between px-2">
                    <div ref={summarizeConversationRef} className="flex text-xs items-center justify-center px-4 py-2 text-muted-foreground rounded-sm border">
                      Summarize Conversation
                    </div>
                    {theme === 'dark' ? <Sun className="w-5 h-5 text-black dark:text-white pr-2" /> : <Moon className="w-5 h-5 text-black dark:text-white pr-2" />}
                  </div>
                  <div className="flex flex-1 flex-col mt-6 gap-4">
                    <div className="flex justify-end">
                      <div className="bg-primary/10 text-foreground text-sm px-4 py-2 mr-2 rounded-full w-fit">
                        <p>What should I do this weekend?</p>
                      </div>
                    </div>
                    <div className="flex justify-start text-sm text-foreground ml-4">
                      <p>You should be hiring me!</p>
                    </div>
                  </div>
                </div>
              </div>
            </motion.div>
          </motion.div>
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, amount: 0, root: pageRef }}
            transition={{ duration: 0.4, ease: 'easeOut', delay: 0.21 }}
            onMouseEnter={() => setIsReflectionHovered(true)}
            onMouseLeave={() => setIsReflectionHovered(false)}
            className="relative flex flex-col items-center justify-center min-h-[22rem] md:min-h-0 min-w-0 md:col-span-2 md:col-start-2 md:row-start-2 border border-gray-200/30 dark:border-white/10 rounded-xl overflow-hidden p-4 sm:p-5 gap-2 shadow-[0_1px_1px_rgba(0,0,0,0.05),0_4px_6px_rgba(34,42,53,0.04),0_24px_68px_rgba(47,48,55,0.05),0_2px_3px_rgba(0,0,0,0.04)] dark:shadow-[0_1px_1px_rgba(255,255,255,0.04),0_4px_6px_rgba(230,230,230,0.03),0_24px_68px_rgba(220,220,220,0.04),0_2px_3px_rgba(255,255,255,0.03)]"
          >
            <motion.p
              animate={{ opacity: isReflectionHovered ? 0.2 : 1, filter: isReflectionHovered ? 'blur(2px)' : 'blur(0px)' }}
              transition={{ duration: 0.3, ease: 'easeInOut' }}
              className="text-xl sm:text-2xl font-bold text-center px-1 break-words max-w-full"
            >
              Memories evolve automatically
            </motion.p>
            <motion.p
              animate={{ opacity: isReflectionHovered ? 0.2 : 1, filter: isReflectionHovered ? 'blur(2px)' : 'blur(0px)' }}
              transition={{ duration: 0.3, ease: 'easeInOut' }}
              className="text-sm text-muted-foreground text-center px-1 break-words max-w-full"
            >
              After every response, a reflection model creates, updates, or merges memories in the background.
            </motion.p>
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: isReflectionHovered ? 1 : 0, filter: isReflectionHovered ? 'blur(0px)' : 'blur(4px)' }}
              transition={{ duration: 0.3, ease: 'easeInOut' }}
              className="absolute inset-0 grid grid-cols-3 items-stretch gap-1.5 sm:gap-3 px-2 py-3 sm:px-5 sm:py-5 pointer-events-none overflow-y-auto overflow-x-hidden"
            >
              {MUTATION_CARDS.map((item, i) => (
                <motion.div
                  key={item.label}
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: isReflectionHovered ? 1 : 0, y: isReflectionHovered ? 0 : 8 }}
                  transition={{ duration: 0.3, ease: 'easeOut', delay: isReflectionHovered ? 0.05 + i * 0.07 : 0 }}
                  className="flex min-h-0 min-w-0 flex-col gap-1.5 sm:gap-2 rounded-lg border border-border bg-muted/30 px-1.5 py-2 sm:px-3 sm:py-2.5"
                >
                  <span className="text-[9px] sm:text-[10px] uppercase tracking-wider sm:tracking-widest font-semibold text-muted-foreground break-words">{item.label}</span>
                  <div className="flex flex-col gap-0.5 sm:gap-1 min-w-0">
                    <p className="text-[9px] sm:text-[10px] text-muted-foreground uppercase tracking-wider sm:tracking-widest">{item.label === 'Created' ? 'Message' : 'Before'}</p>
                    {Array.isArray(item.before) ? (
                      <div className="flex flex-col gap-0.5 min-w-0">
                        {(item.before as string[]).map((b, j) => (
                          <p key={j} className="text-[10px] sm:text-xs text-muted-foreground line-through leading-snug sm:leading-relaxed break-words">{b}</p>
                        ))}
                      </div>
                    ) : (
                      <p className={`text-[10px] sm:text-xs leading-snug sm:leading-relaxed break-words ${item.label === 'Created' ? 'text-muted-foreground italic' : 'text-muted-foreground line-through'}`}>{item.before as string}</p>
                    )}
                  </div>
                  <div className="w-full h-px bg-border/50 shrink-0" />
                  <div className="flex flex-col gap-1 min-w-0">
                    <p className="text-[9px] sm:text-[10px] text-muted-foreground uppercase tracking-wider sm:tracking-widest">After</p>
                    <p className="text-[10px] sm:text-xs text-foreground leading-snug sm:leading-relaxed break-words">{item.after}</p>
                  </div>
                </motion.div>
              ))}
            </motion.div>
          </motion.div>
        </div>
      </section>
      <footer className="w-full border-t border-border py-8 mt-16 relative z-10">
        <div className="w-full max-w-7xl mx-auto px-4 flex flex-col items-center gap-2 text-center">
          <p className="text-sm text-muted-foreground">Built with React · FastAPI · PostgreSQL + pgvector · OpenAI · MCP</p>
          <p className="text-xs text-muted-foreground/60">© {new Date().getFullYear()} Greeshmanth Varma · Portfolio project</p>
        </div>
      </footer>
    </div>
  )
}
