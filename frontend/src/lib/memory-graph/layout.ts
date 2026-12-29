/** Minimal force-directed layout: springs, repulsion, collision, and gravity. */

export interface LayoutNode {
  id: string
  x: number
  y: number
  vx: number
  vy: number
  /** Half extents of the bounding box that other nodes are kept out of. */
  halfWidth: number
  halfHeight: number
  /** Held in place while being dragged. */
  pinned: boolean
}

export interface LayoutLink<N extends LayoutNode> {
  source: N
  target: N
  distance: number
}

const ALPHA_MIN = 0.005
const ALPHA_DECAY = 0.0228
const VELOCITY_KEEP = 0.6
const REPULSION = 420
const REPULSION_RANGE = 520
const COLLISION_PADDING = 10
// Weaker pull along x spreads the graph out to suit landscape containers.
const GRAVITY_X = 0.045
const GRAVITY_Y = 0.075
// Nothing else holds unlinked nodes, so without extra pull they drift into a wide ring.
const UNLINKED_GRAVITY = 2.2

/** Deterministic sunflower spiral, so the same graph always settles the same way. */
export function initialPosition(index: number): { x: number; y: number } {
  const radius = 26 * Math.sqrt(index + 0.5)
  const angle = index * Math.PI * (3 - Math.sqrt(5))
  return { x: radius * Math.cos(angle), y: radius * Math.sin(angle) }
}

export class ForceLayout<N extends LayoutNode> {
  private alpha = 1
  private readonly springs: { link: LayoutLink<N>; strength: number; bias: number }[]
  private readonly nodes: N[]
  private readonly gravity: number[]

  constructor(nodes: N[], links: LayoutLink<N>[], alpha = 1) {
    this.nodes = nodes
    this.alpha = alpha
    const degree = new Map<N, number>()
    for (const { source, target } of links) {
      degree.set(source, (degree.get(source) ?? 0) + 1)
      degree.set(target, (degree.get(target) ?? 0) + 1)
    }
    this.gravity = nodes.map((node) => (degree.has(node) ? 1 : UNLINKED_GRAVITY))
    // Hubs get weaker springs and move less than their leaves, which keeps them stable.
    this.springs = links.map((link) => {
      const s = degree.get(link.source)!
      const t = degree.get(link.target)!
      return { link, strength: 1 / Math.min(s, t), bias: s / (s + t) }
    })
  }

  get active(): boolean {
    return this.alpha > ALPHA_MIN
  }

  reheat(alpha: number) {
    this.alpha = Math.max(this.alpha, alpha)
  }

  /** Runs most of the simulation up front, bounded so large graphs don't block the page. */
  settle(maxTicks = 220, maxPairs = 12_000_000) {
    const pairs = (this.nodes.length * this.nodes.length) / 2 || 1
    const ticks = Math.min(maxTicks, Math.ceil(maxPairs / pairs))
    for (let i = 0; i < ticks && this.active; i++) this.tick()
  }

  tick() {
    const { nodes } = this
    this.alpha -= this.alpha * ALPHA_DECAY

    for (const { link, strength, bias } of this.springs) {
      const { source, target, distance } = link
      let dx = target.x + target.vx - source.x - source.vx
      let dy = target.y + target.vy - source.y - source.vy
      const length = Math.hypot(dx, dy) || 1
      const pull = ((length - distance) / length) * this.alpha * strength
      dx *= pull
      dy *= pull
      target.vx -= dx * bias
      target.vy -= dy * bias
      source.vx += dx * (1 - bias)
      source.vy += dy * (1 - bias)
    }

    for (let i = 0; i < nodes.length; i++) {
      const a = nodes[i]
      for (let j = i + 1; j < nodes.length; j++) {
        const b = nodes[j]
        // The index-based nudge separates nodes that sit exactly on top of each other.
        const dx = b.x - a.x || (j - i) * 0.01
        const dy = b.y - a.y || (i + 1) * 0.01
        const distanceSq = dx * dx + dy * dy
        if (distanceSq > REPULSION_RANGE * REPULSION_RANGE) continue
        const push = (REPULSION * this.alpha) / Math.max(distanceSq, 100)
        let pushX = dx * push
        let pushY = dy * push
        // Boxes rather than circles, because entity pills are much wider than they are tall.
        const overlapX = a.halfWidth + b.halfWidth + COLLISION_PADDING - Math.abs(dx)
        const overlapY = a.halfHeight + b.halfHeight + COLLISION_PADDING - Math.abs(dy)
        if (overlapX > 0 && overlapY > 0) {
          if (overlapX < overlapY) pushX += Math.sign(dx) * overlapX * 0.4
          else pushY += Math.sign(dy) * overlapY * 0.4
        }
        a.vx -= pushX
        a.vy -= pushY
        b.vx += pushX
        b.vy += pushY
      }
    }

    nodes.forEach((node, i) => {
      if (node.pinned) {
        node.vx = 0
        node.vy = 0
        return
      }
      const pull = this.gravity[i] * this.alpha
      node.vx = (node.vx - node.x * GRAVITY_X * pull) * VELOCITY_KEEP
      node.vy = (node.vy - node.y * GRAVITY_Y * pull) * VELOCITY_KEEP
      node.x += node.vx
      node.y += node.vy
    })
  }
}
