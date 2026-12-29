import { motion } from 'motion/react'
import BentoCard from '@/components/landing/BentoCard'
import Highlight from '@/components/landing/Highlight'
import { Badge } from '@/components/ui/badge'
import { ENTITY_GROUPS, type EntityGroup } from '@/lib/memory-graph/style'
import { cn } from '@/lib/utils'

interface GraphNode {
  id: string
  label: string
  group: EntityGroup
  x: number
  y: number
  /** Position in the recall path; nodes without one stay neutral. */
  step?: number
  isSuperseded?: boolean
}

interface GraphEdge {
  from: string
  to: string
  label: string
  step?: number
  isSuperseded?: boolean
}

const NODES: GraphNode[] = [
  { id: 'user', label: 'User', group: 'person', x: 38, y: 34, step: 0 },
  { id: 'alex', label: 'Alex', group: 'person', x: 180, y: 34, step: 0 },
  { id: 'acme', label: 'Acme Corp', group: 'organization', x: 322, y: 34, step: 1 },
  { id: 'club', label: 'Paper Club', group: 'concept', x: 322, y: 146, step: 2 },
  { id: 'sf', label: 'San Francisco', group: 'location', x: 180, y: 146 },
  { id: 'austin', label: 'Austin', group: 'location', x: 38, y: 146, isSuperseded: true },
]

const EDGES: GraphEdge[] = [
  { from: 'user', to: 'alex', label: 'RAN_WITH', step: 0 },
  { from: 'alex', to: 'acme', label: 'WORKS_AT', step: 1 },
  { from: 'acme', to: 'club', label: 'HOSTS', step: 2 },
  { from: 'austin', to: 'sf', label: 'SUPERSEDED_BY', isSuperseded: true },
]

const RECALL_PATH = [
  { memory: 'Ran with Alex', via: 'match' },
  { memory: 'Alex works at Acme Corp', via: 'hop 1' },
  { memory: 'Acme Corp hosts Paper Club', via: 'hop 2' },
]

const NODE_RADIUS = 17
const EDGE_GAP = 5
const STEP_DELAY = 0.35

const nodeById = new Map(NODES.map((node) => [node.id, node]))

function edgeGeometry(edge: GraphEdge) {
  const from = nodeById.get(edge.from)!
  const to = nodeById.get(edge.to)!
  const length = Math.hypot(to.x - from.x, to.y - from.y)
  const ux = (to.x - from.x) / length
  const uy = (to.y - from.y) / length
  const inset = NODE_RADIUS + EDGE_GAP
  // A vertical edge leaves through the node's own label, so it starts below the text.
  const startInset = uy > 0.5 ? inset + 16 : inset
  const x1 = from.x + ux * startInset
  const y1 = from.y + uy * startInset
  const x2 = to.x - ux * inset
  const y2 = to.y - uy * inset
  return {
    line: `M${x1} ${y1}L${x2} ${y2}`,
    arrow: `M${x2 - ux * 5 - uy * 3.5} ${y2 - uy * 5 + ux * 3.5}L${x2} ${y2}L${x2 - ux * 5 + uy * 3.5} ${y2 - uy * 5 - ux * 3.5}`,
    label: uy > 0.5
      ? { x: x1 - 8, y: (y1 + y2) / 2 + 3, textAnchor: 'end' as const }
      : { x: (x1 + x2) / 2, y: y1 - 8, textAnchor: 'middle' as const },
  }
}

function glow(isActive: boolean, step: number, offset = 0) {
  return {
    initial: false,
    animate: { opacity: isActive ? 1 : 0 },
    transition: { duration: 0.3, ease: 'easeOut' as const, delay: isActive ? step * STEP_DELAY + offset : 0 },
  }
}

function Graph({ isActive }: { isActive: boolean }) {
  return (
    <svg
      viewBox="0 0 360 190"
      role="img"
      aria-label="Knowledge graph. User ran with Alex, Alex works at Acme Corp, and Acme Corp hosts Paper Club. Austin is superseded by San Francisco."
      className="mx-auto w-full max-w-md"
      fill="none"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {EDGES.map((edge) => {
        const { line, arrow, label } = edgeGeometry(edge)
        return (
          <g key={edge.label}>
            <path d={line} className="stroke-foreground/30" strokeDasharray={edge.isSuperseded ? '4 4' : undefined} />
            <path d={arrow} className="stroke-foreground/30" />
            {edge.step !== undefined && (
              <motion.g {...glow(isActive, edge.step)} className="stroke-chart-2" strokeWidth={2}>
                <path d={line} />
                <path d={arrow} />
              </motion.g>
            )}
            <text {...label} className="fill-muted-foreground font-mono text-[8.5px]">{edge.label}</text>
          </g>
        )
      })}

      {NODES.map((node) => (
        <g key={node.id} transform={`translate(${node.x} ${node.y})`}>
          <circle
            r={NODE_RADIUS}
            className="fill-background stroke-foreground/30"
            strokeDasharray={node.isSuperseded ? '4 4' : undefined}
          />
          {node.step !== undefined && (
            <motion.circle
              {...glow(isActive, node.step, node.id === 'user' ? 0 : 0.15)}
              r={NODE_RADIUS}
              className="fill-chart-2/15 stroke-chart-2"
              strokeWidth={2}
            />
          )}
          <path
            d={ENTITY_GROUPS[node.group].glyph}
            transform="translate(-7.5 -7.5) scale(0.625)"
            strokeWidth={2}
            className={node.isSuperseded ? 'stroke-muted-foreground' : 'stroke-foreground'}
          />
          <text
            y={NODE_RADIUS + 14}
            textAnchor="middle"
            className={cn(
              'text-[11px] font-medium',
              node.isSuperseded ? 'fill-muted-foreground line-through' : 'fill-foreground',
            )}
          >
            {node.label}
          </text>
        </g>
      ))}
    </svg>
  )
}

export default function GraphCard({ className }: { className?: string }) {
  return (
    <BentoCard
      title="2-hop temporal knowledge graph"
      description="Recall follows people, places, and organizations to facts a keyword or vector match would miss."
      className={className}
    >
      {(isActive) => (
        <div className="flex flex-1 flex-col justify-between gap-5">
          <Graph isActive={isActive} />
          <div className="space-y-2.5">
            <p className="text-sm">“Which club could my running partner get me into?”</p>
            <ol aria-label="Recall path" className="flex flex-wrap gap-1.5">
              {RECALL_PATH.map((hop, i) => (
                <li key={hop.via} className="max-w-full">
                  <Badge variant="outline" className="relative h-6 max-w-full bg-background/40 font-normal">
                    <Highlight isActive={isActive} delay={i * STEP_DELAY} />
                    <span className="truncate">{hop.memory}</span>
                    <span className="text-muted-foreground">{hop.via}</span>
                  </Badge>
                </li>
              ))}
            </ol>
          </div>
        </div>
      )}
    </BentoCard>
  )
}
