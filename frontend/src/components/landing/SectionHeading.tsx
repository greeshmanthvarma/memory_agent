import type { ReactNode } from 'react'
import { motion } from 'motion/react'
import { EASE_OUT } from '@/components/landing/constants'

export default function SectionHeading({ id, children }: { id: string; children: ReactNode }) {
  return (
    <motion.h2
      id={id}
      initial={{ opacity: 0, y: 12 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true }}
      transition={{ duration: 0.4, ease: EASE_OUT }}
      className="text-center text-sm font-medium tracking-widest text-muted-foreground uppercase"
    >
      {children}
    </motion.h2>
  )
}
