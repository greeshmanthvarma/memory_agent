import { motion } from 'motion/react'
import { cn } from '@/lib/utils'

interface HighlightProps {
  isActive: boolean
  /** Seconds to wait before lighting up, so several highlights can tell a sequence. */
  delay?: number
  className?: string
}

/** Tinted overlay for a `relative` parent. Lights up in sequence and clears all at once. */
export default function Highlight({ isActive, delay = 0, className }: HighlightProps) {
  return (
    <motion.span
      aria-hidden="true"
      initial={false}
      animate={{ opacity: isActive ? 1 : 0 }}
      transition={{ duration: 0.25, ease: 'easeOut', delay: isActive ? delay : 0 }}
      className={cn(
        'pointer-events-none absolute inset-0 rounded-[inherit] bg-chart-2/12 ring-1 ring-chart-2/50 ring-inset',
        className,
      )}
    />
  )
}
