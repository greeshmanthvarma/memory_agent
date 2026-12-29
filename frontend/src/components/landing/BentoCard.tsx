import { useRef, useState, type MouseEvent, type PointerEvent, type ReactNode } from 'react'
import { Play, RotateCcw } from 'lucide-react'
import { motion } from 'motion/react'
import { EASE_OUT } from '@/components/landing/constants'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { cn } from '@/lib/utils'

interface BentoCardProps {
  title: string
  description: string
  className?: string
  /** Must read as complete when inactive; `isActive` only replays or highlights what is already there. */
  children: (isActive: boolean) => ReactNode
}

const MotionCard = motion.create(Card)

/** Plays its demo on hover with a mouse, on tap with touch, and on Enter or Space from the play button. */
export default function BentoCard({ title, description, className, children }: BentoCardProps) {
  const [isActive, setIsActive] = useState(false)
  const lastPointerType = useRef('')

  function handleHover(event: PointerEvent, active: boolean) {
    if (event.pointerType === 'mouse') setIsActive(active)
  }

  function handleClick(event: MouseEvent) {
    // Hover already drives the mouse. Keyboard activation of the play button arrives as a click with detail 0.
    const isKeyboard = event.detail === 0
    if (isKeyboard || lastPointerType.current !== 'mouse') setIsActive((active) => !active)
  }

  return (
    <MotionCard
      initial={{ opacity: 0, y: 20 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.1 }}
      transition={{ duration: 0.5, ease: EASE_OUT }}
      onPointerEnter={(event) => handleHover(event, true)}
      onPointerLeave={(event) => handleHover(event, false)}
      onPointerDown={(event) => { lastPointerType.current = event.pointerType }}
      onClick={handleClick}
      className={cn(
        'min-w-0 gap-5 overflow-hidden bg-card/60 py-5 backdrop-blur-xl transition-[border-color] duration-200 pointer-coarse:cursor-pointer',
        isActive && 'border-foreground/25',
        className,
      )}
    >
      <CardHeader className="gap-1.5 px-5">
        <CardTitle className="text-lg leading-tight text-balance sm:text-xl">
          <h3>{title}</h3>
        </CardTitle>
        <CardDescription className="col-span-full text-pretty">{description}</CardDescription>
        <CardAction className="row-span-1">
          <Button
            variant="outline"
            size="xs"
            aria-pressed={isActive}
            aria-label={`Play demo: ${title}`}
            className="cursor-pointer rounded-full font-normal text-muted-foreground pointer-fine:size-6 pointer-fine:px-0"
          >
            {isActive ? <RotateCcw /> : <Play />}
            <span className="pointer-fine:hidden">{isActive ? 'Reset' : 'Tap to play'}</span>
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="flex min-w-0 flex-1 flex-col px-5">{children(isActive)}</CardContent>
    </MotionCard>
  )
}
