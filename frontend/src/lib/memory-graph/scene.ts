import { ForceLayout, initialPosition, type LayoutLink, type LayoutNode } from "@/lib/memory-graph/layout"
import { ENTITY_GROUPS, entityGroup, KIND_COLOR_VARS, type EntityGroup } from "@/lib/memory-graph/style"
import type { GraphEdge, GraphNode, MemoryKind } from "@/types"

interface SceneNode extends LayoutNode {
  data: GraphNode
  label: string
  opacity: number
}

interface SceneEdge extends LayoutLink<SceneNode> {
  data: GraphEdge
  /** Perpendicular offset that fans out several relations between the same two entities. */
  bend: number
  expired: boolean
}

interface View {
  scale: number
  x: number
  y: number
}

interface Palette {
  background: string
  card: string
  foreground: string
  muted: string
  border: string
  supersedes: string
  kinds: Record<MemoryKind, string>
}

export interface HoverInfo {
  node: GraphNode
  /** Where to put a tooltip, in CSS pixels relative to the canvas; below the node when there's no room above. */
  x: number
  y: number
  below: boolean
}

export interface SceneCallbacks {
  onNodeClick: (node: GraphNode) => void
  onBackgroundClick: () => void
  onHover: (info: HoverInfo | null) => void
}

const MIN_SCALE = 0.15
const MAX_SCALE = 4
const FIT_PADDING = 56
const MAX_FIT_SCALE = 1.35
const CLICK_SLOP = 5
const TOOLTIP_GAP = 8
const TOOLTIP_HALF_WIDTH = 132
const TOOLTIP_HEADROOM = 72
const VIEW_ANIMATION_MS = 280
const DIMMED = 0.12
const PILL_HEIGHT = 26
const PILL_ICON = 13
const LABEL_MAX_CHARS = 26
const LINK_DISTANCE: Record<GraphEdge["kind"], number> = { relation: 150, mention: 85, supersedes: 95 }
const FONT_FAMILY = "Geist, system-ui, sans-serif"

const GLYPHS = Object.fromEntries(
  Object.entries(ENTITY_GROUPS).map(([group, { glyph }]) => [group, new Path2D(glyph)]),
) as Record<EntityGroup, Path2D>

function truncate(text: string, max: number): string {
  return text.length <= max ? text : `${text.slice(0, max - 1).trimEnd()}…`
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

/**
 * Owns the canvas: layout, camera, hit-testing, and drawing. React only tells it what to show,
 * so pointer moves and simulation frames never re-render the component tree.
 */
export class MemoryGraphScene {
  private readonly canvas: HTMLCanvasElement
  private readonly context: CanvasRenderingContext2D
  private readonly callbacks: SceneCallbacks
  private readonly resizeObserver: ResizeObserver
  private readonly themeObserver: MutationObserver
  private readonly reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)")

  private nodes: SceneNode[] = []
  private edges: SceneEdge[] = []
  private neighbours = new Map<string, Set<string>>()
  private readonly nodeCache = new Map<string, SceneNode>()
  private layout = new ForceLayout<SceneNode>([], [])
  private palette!: Palette

  private width = 0
  private height = 0
  private view: View = { scale: 1, x: 0, y: 0 }
  private viewAnimation: { from: View; to: View; start: number } | null = null
  private hasFitted = false
  private showMentions = true
  private selectedId: string | null = null
  private searchMatches: Set<string> | null = null
  private hoveredId: string | null = null
  private frame = 0

  private readonly pointers = new Map<number, { x: number; y: number }>()
  private gesture:
    | { type: "node"; node: SceneNode; startX: number; startY: number; moved: boolean }
    | { type: "pan"; startX: number; startY: number; moved: boolean }
    | { type: "pinch"; distance: number }
    | null = null

  constructor(canvas: HTMLCanvasElement, callbacks: SceneCallbacks) {
    this.canvas = canvas
    this.context = canvas.getContext("2d")!
    this.callbacks = callbacks
    this.readPalette()

    this.resizeObserver = new ResizeObserver(() => this.resize())
    this.resizeObserver.observe(canvas)
    // ThemeProvider toggles `.dark` on <html> after children's effects run, so watch the class itself.
    this.themeObserver = new MutationObserver(() => {
      this.readPalette()
      this.requestFrame()
    })
    this.themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] })

    canvas.addEventListener("pointerdown", this.handlePointerDown)
    canvas.addEventListener("pointermove", this.handlePointerMove)
    canvas.addEventListener("pointerup", this.handlePointerUp)
    canvas.addEventListener("pointercancel", this.handlePointerUp)
    canvas.addEventListener("pointerleave", this.handlePointerLeave)
    canvas.addEventListener("wheel", this.handleWheel, { passive: false })

    // Pill widths depend on text metrics, which change once the web font arrives.
    document.fonts?.ready.then(() => {
      if (this.frame === -1) return
      this.nodes.forEach((node) => this.measure(node))
      this.requestFrame()
    })
  }

  destroy() {
    cancelAnimationFrame(this.frame)
    this.frame = -1
    this.resizeObserver.disconnect()
    this.themeObserver.disconnect()
    this.canvas.removeEventListener("pointerdown", this.handlePointerDown)
    this.canvas.removeEventListener("pointermove", this.handlePointerMove)
    this.canvas.removeEventListener("pointerup", this.handlePointerUp)
    this.canvas.removeEventListener("pointercancel", this.handlePointerUp)
    this.canvas.removeEventListener("pointerleave", this.handlePointerLeave)
    this.canvas.removeEventListener("wheel", this.handleWheel)
  }

  // -------------------------------------------------------------------------
  // State pushed from React
  // -------------------------------------------------------------------------

  setGraph(nodes: GraphNode[], edges: GraphEdge[]) {
    const isFirst = this.nodes.length === 0
    this.nodes = nodes.map((data, index) => {
      // Nodes that were on screen before (e.g. re-enabled by a toggle) keep their place.
      const node = this.nodeCache.get(data.id) ?? {
        id: data.id, ...initialPosition(index), vx: 0, vy: 0, pinned: false,
        data, label: "", halfWidth: 0, halfHeight: 0, opacity: 1,
      }
      node.data = data
      this.measure(node)
      this.nodeCache.set(data.id, node)
      return node
    })

    const byId = new Map(this.nodes.map((node) => [node.id, node]))
    const now = Date.now()
    this.edges = edges.flatMap((data) => {
      const source = byId.get(data.source)
      const target = byId.get(data.target)
      if (!source || !target || source === target) return []
      const expired = data.valid_to != null && Date.parse(data.valid_to) < now
      return [{ data, source, target, distance: LINK_DISTANCE[data.kind], bend: 0, expired }]
    })
    this.fanOutParallelRelations()
    this.rebuildNeighbours()

    this.layout = new ForceLayout(this.nodes, this.edges, isFirst ? 1 : 0.35)
    if (isFirst || this.reducedMotion.matches) this.layout.settle(this.reducedMotion.matches ? 400 : 220)
    if (isFirst) this.fit(false)
    this.requestFrame()
  }

  setShowMentions(show: boolean) {
    // Mentions keep shaping the layout while hidden, so toggling them doesn't move anything.
    this.showMentions = show
    this.rebuildNeighbours()
    this.requestFrame()
  }

  setSelected(id: string | null) {
    this.selectedId = id
    this.requestFrame()
  }

  setSearchMatches(ids: Set<string> | null) {
    this.searchMatches = ids
    this.requestFrame()
  }

  // -------------------------------------------------------------------------
  // Camera
  // -------------------------------------------------------------------------

  zoomBy(factor: number) {
    this.moveView(this.zoomedView(factor, this.width / 2, this.height / 2), true)
  }

  fit(animate = true) {
    if (this.nodes.length === 0 || this.width === 0) return
    let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity
    for (const node of this.nodes) {
      left = Math.min(left, node.x - node.halfWidth)
      right = Math.max(right, node.x + node.halfWidth)
      top = Math.min(top, node.y - node.halfHeight)
      bottom = Math.max(bottom, node.y + node.halfHeight)
    }
    const scale = clamp(
      Math.min(
        Math.max(this.width - FIT_PADDING * 2, 80) / (right - left),
        Math.max(this.height - FIT_PADDING * 2, 80) / (bottom - top),
      ),
      MIN_SCALE,
      MAX_FIT_SCALE,
    )
    this.hasFitted = true
    this.moveView(
      {
        scale,
        x: this.width / 2 - ((left + right) / 2) * scale,
        y: this.height / 2 - ((top + bottom) / 2) * scale,
      },
      animate,
    )
  }

  /** Recomputes the layout from scratch and refits it. */
  reset() {
    this.nodes.forEach((node, index) => Object.assign(node, initialPosition(index), { vx: 0, vy: 0 }))
    this.layout = new ForceLayout(this.nodes, this.edges)
    this.layout.settle(400)
    this.fit()
  }

  /** `anchorY` is where the node lands vertically, from 0 (top) to 1 (bottom). */
  centerOn(id: string, anchorY = 0.5) {
    const node = this.nodes.find((n) => n.id === id)
    if (!node) return
    const scale = Math.max(this.view.scale, 1)
    this.moveView({ scale, x: this.width / 2 - node.x * scale, y: this.height * anchorY - node.y * scale }, true)
  }

  private zoomedView(factor: number, anchorX: number, anchorY: number): View {
    const current = this.viewAnimation?.to ?? this.view
    const scale = clamp(current.scale * factor, MIN_SCALE, MAX_SCALE)
    const ratio = scale / current.scale
    return { scale, x: anchorX - (anchorX - current.x) * ratio, y: anchorY - (anchorY - current.y) * ratio }
  }

  private moveView(to: View, animate: boolean) {
    this.clearHover()
    if (animate && !this.reducedMotion.matches) {
      this.viewAnimation = { from: { ...this.view }, to, start: performance.now() }
    } else {
      this.viewAnimation = null
      this.view = to
    }
    this.requestFrame()
  }

  private resize() {
    const { clientWidth, clientHeight } = this.canvas
    if (clientWidth === 0 || clientHeight === 0) return
    // Keep whatever is centered in place when the container changes size.
    this.view.x += (clientWidth - this.width) / 2
    this.view.y += (clientHeight - this.height) / 2
    this.width = clientWidth
    this.height = clientHeight
    const ratio = window.devicePixelRatio || 1
    this.canvas.width = Math.round(clientWidth * ratio)
    this.canvas.height = Math.round(clientHeight * ratio)
    if (!this.hasFitted) this.fit(false)
    this.draw() // resizing cleared the canvas, so repaint before the browser does
  }

  // -------------------------------------------------------------------------
  // Pointer input
  // -------------------------------------------------------------------------

  private localPoint(event: MouseEvent): { x: number; y: number } {
    const bounds = this.canvas.getBoundingClientRect()
    return { x: event.clientX - bounds.left, y: event.clientY - bounds.top }
  }

  private toWorld(x: number, y: number): { x: number; y: number } {
    return { x: (x - this.view.x) / this.view.scale, y: (y - this.view.y) / this.view.scale }
  }

  private nodeAt(x: number, y: number): SceneNode | null {
    const point = this.toWorld(x, y)
    const slop = 4 / this.view.scale
    for (let i = this.nodes.length - 1; i >= 0; i--) {
      const node = this.nodes[i]
      const dx = Math.abs(point.x - node.x)
      const dy = Math.abs(point.y - node.y)
      const hit =
        node.data.kind === "memory"
          ? Math.hypot(dx, dy) <= node.halfWidth + slop
          : dx <= node.halfWidth + slop && dy <= node.halfHeight + slop
      if (hit) return node
    }
    return null
  }

  private pinchDistance(): number {
    const [a, b] = [...this.pointers.values()]
    return Math.hypot(a.x - b.x, a.y - b.y)
  }

  private readonly handlePointerDown = (event: PointerEvent) => {
    if (event.button !== 0) return
    const point = this.localPoint(event)
    this.canvas.setPointerCapture(event.pointerId)
    this.pointers.set(event.pointerId, point)
    this.viewAnimation = null

    if (this.pointers.size === 2) {
      this.releaseDraggedNode()
      this.gesture = { type: "pinch", distance: this.pinchDistance() }
      return
    }
    if (this.pointers.size > 2) return
    const node = this.nodeAt(point.x, point.y)
    const start = { startX: point.x, startY: point.y, moved: false }
    this.gesture = node ? { type: "node", node, ...start } : { type: "pan", ...start }
  }

  private readonly handlePointerMove = (event: PointerEvent) => {
    const point = this.localPoint(event)
    const previous = this.pointers.get(event.pointerId)
    if (!previous || !this.gesture) {
      if (event.pointerType !== "touch") this.updateHover(this.nodeAt(point.x, point.y))
      return
    }

    if (this.gesture.type === "pinch") {
      this.pointers.set(event.pointerId, point)
      const [a, b] = [...this.pointers.values()]
      const distance = this.pinchDistance()
      this.moveView(this.zoomedView(distance / (this.gesture.distance || 1), (a.x + b.x) / 2, (a.y + b.y) / 2), false)
      this.gesture.distance = distance
      return
    }

    if (!this.gesture.moved) {
      if (Math.hypot(point.x - this.gesture.startX, point.y - this.gesture.startY) < CLICK_SLOP) return
      this.gesture.moved = true
      this.canvas.style.cursor = "grabbing"
      this.callbacks.onHover(null)
    }
    this.pointers.set(event.pointerId, point)

    if (this.gesture.type === "node") {
      const { node } = this.gesture
      node.pinned = true
      node.x += (point.x - previous.x) / this.view.scale
      node.y += (point.y - previous.y) / this.view.scale
      this.layout.reheat(0.25)
      this.requestFrame()
    } else {
      this.view.x += point.x - previous.x
      this.view.y += point.y - previous.y
      this.requestFrame()
    }
  }

  private readonly handlePointerUp = (event: PointerEvent) => {
    if (!this.pointers.delete(event.pointerId)) return
    const gesture = this.gesture
    this.releaseDraggedNode()
    this.gesture = null
    this.canvas.style.cursor = this.hoveredId ? "pointer" : "grab"
    if (event.type === "pointercancel" || !gesture || gesture.type === "pinch" || gesture.moved) return
    if (gesture.type === "node") this.callbacks.onNodeClick(gesture.node.data)
    else this.callbacks.onBackgroundClick()
  }

  private readonly handlePointerLeave = () => {
    if (!this.gesture) this.clearHover()
  }

  private readonly handleWheel = (event: WheelEvent) => {
    event.preventDefault()
    const point = this.localPoint(event)
    const pixels = event.deltaMode === WheelEvent.DOM_DELTA_LINE ? event.deltaY * 16 : event.deltaY
    // Trackpad pinches arrive as ctrl+wheel with much smaller deltas.
    const speed = event.ctrlKey ? 0.01 : 0.0016
    this.moveView(this.zoomedView(Math.exp(-clamp(pixels, -240, 240) * speed), point.x, point.y), false)
  }

  private releaseDraggedNode() {
    if (this.gesture?.type === "node") this.gesture.node.pinned = false
  }

  private updateHover(node: SceneNode | null) {
    if ((node?.id ?? null) === this.hoveredId) return
    this.hoveredId = node?.id ?? null
    this.canvas.style.cursor = node ? "pointer" : "grab"
    this.callbacks.onHover(node && this.tooltipAnchor(node))
    this.requestFrame()
  }

  private tooltipAnchor(node: SceneNode): HoverInfo {
    const { scale, x, y } = this.view
    const top = (node.y - node.halfHeight) * scale + y
    const bottom = (node.y + node.halfHeight) * scale + y
    const below = top < TOOLTIP_HEADROOM
    return {
      node: node.data,
      x: clamp(node.x * scale + x, TOOLTIP_HALF_WIDTH, Math.max(this.width - TOOLTIP_HALF_WIDTH, TOOLTIP_HALF_WIDTH)),
      y: below ? bottom + TOOLTIP_GAP : top - TOOLTIP_GAP,
      below,
    }
  }

  private clearHover() {
    if (this.hoveredId !== null) this.updateHover(null)
  }

  // -------------------------------------------------------------------------
  // Derived graph data
  // -------------------------------------------------------------------------

  private measure(node: SceneNode) {
    if (node.data.kind === "memory") {
      const radius = 7 + clamp(node.data.importance_score, 1, 10) * 0.75
      node.label = truncate(node.data.label, LABEL_MAX_CHARS)
      node.halfWidth = node.halfHeight = radius
      return
    }
    this.context.font = `500 12px ${FONT_FAMILY}`
    node.label = truncate(node.data.label, LABEL_MAX_CHARS)
    node.halfWidth = (this.context.measureText(node.label).width + PILL_ICON + 26) / 2
    node.halfHeight = PILL_HEIGHT / 2
  }

  private fanOutParallelRelations() {
    const groups = new Map<string, SceneEdge[]>()
    for (const edge of this.edges) {
      if (edge.data.kind !== "relation") continue
      const key = [edge.source.id, edge.target.id].sort().join("|")
      groups.set(key, [...(groups.get(key) ?? []), edge])
    }
    for (const group of groups.values()) {
      group.forEach((edge, i) => {
        const offset = (i - (group.length - 1) / 2) * 34
        // The normal flips with direction, so flip opposite edges back onto their own lane.
        edge.bend = edge.source.id < edge.target.id ? offset : -offset
      })
    }
  }

  private rebuildNeighbours() {
    this.neighbours = new Map(this.nodes.map((node) => [node.id, new Set<string>()]))
    for (const { data, source, target } of this.edges) {
      if (data.kind === "mention" && !this.showMentions) continue
      this.neighbours.get(source.id)!.add(target.id)
      this.neighbours.get(target.id)!.add(source.id)
    }
  }

  /** What to emphasize: the hovered node, else search matches, else the selected entity. */
  private emphasis(): { focusId: string | null; ids: Set<string> | null } {
    const focusId = this.hoveredId ?? (this.searchMatches ? null : this.selectedId)
    if (focusId && this.neighbours.has(focusId)) {
      return { focusId, ids: new Set([focusId, ...this.neighbours.get(focusId)!]) }
    }
    return { focusId: null, ids: this.searchMatches }
  }

  // -------------------------------------------------------------------------
  // Drawing
  // -------------------------------------------------------------------------

  private readPalette() {
    const styles = getComputedStyle(document.documentElement)
    const read = (name: string) => styles.getPropertyValue(name).trim()
    this.palette = {
      background: read("--background"),
      card: read("--card"),
      foreground: read("--foreground"),
      muted: read("--muted-foreground"),
      border: read("--ring"),
      supersedes: read("--chart-5"),
      kinds: {
        core: read(KIND_COLOR_VARS.core),
        semantic: read(KIND_COLOR_VARS.semantic),
        episodic: read(KIND_COLOR_VARS.episodic),
        procedural: read(KIND_COLOR_VARS.procedural),
      },
    }
  }

  private requestFrame() {
    if (this.frame === 0) this.frame = requestAnimationFrame(this.renderFrame)
  }

  private readonly renderFrame = (now: number) => {
    this.frame = 0
    if (this.viewAnimation) {
      const { from, to, start } = this.viewAnimation
      const t = clamp((now - start) / VIEW_ANIMATION_MS, 0, 1)
      const eased = 1 - (1 - t) ** 3
      this.view = {
        scale: from.scale + (to.scale - from.scale) * eased,
        x: from.x + (to.x - from.x) * eased,
        y: from.y + (to.y - from.y) * eased,
      }
      if (t === 1) this.viewAnimation = null
    }
    if (this.layout.active) this.layout.tick()

    const fading = this.draw()
    if (fading || this.viewAnimation || this.layout.active) this.requestFrame()
  }

  /** Paints one frame. Returns true while node opacities are still easing towards their target. */
  private draw(): boolean {
    const { context: ctx, view, width, height } = this
    const ratio = window.devicePixelRatio || 1
    const { focusId, ids } = this.emphasis()

    let fading = false
    for (const node of this.nodes) {
      const target = !ids || ids.has(node.id) ? 1 : DIMMED
      const gap = target - node.opacity
      if (Math.abs(gap) < 0.01 || this.reducedMotion.matches) node.opacity = target
      else {
        node.opacity += gap * 0.25
        fading = true
      }
    }

    ctx.setTransform(1, 0, 0, 1, 0, 0)
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height)
    ctx.setTransform(ratio * view.scale, 0, 0, ratio * view.scale, ratio * view.x, ratio * view.y)

    for (const edge of this.edges) {
      if (edge.data.kind === "mention" && !this.showMentions) continue
      this.drawEdge(edge, focusId)
    }
    for (const node of this.nodes) {
      if (node.data.kind === "memory") this.drawMemory(node)
      else this.drawEntity(node)
    }

    ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
    this.drawLabels(focusId, ids, width, height)
    ctx.globalAlpha = 1
    return fading
  }

  private edgeOpacity(edge: SceneEdge, focusId: string | null): number {
    // With a focused node, only its own edges stay lit, not every edge between its neighbours.
    if (focusId) return edge.source.id === focusId || edge.target.id === focusId ? 1 : DIMMED
    return Math.min(edge.source.opacity, edge.target.opacity)
  }

  private edgeMidpoint({ source, target, bend }: SceneEdge): { x: number; y: number } {
    const dx = target.x - source.x
    const dy = target.y - source.y
    const length = Math.hypot(dx, dy) || 1
    return {
      x: (source.x + target.x) / 2 - (dy / length) * bend,
      y: (source.y + target.y) / 2 + (dx / length) * bend,
    }
  }

  private drawEdge(edge: SceneEdge, focusId: string | null) {
    const { context: ctx, palette, view } = this
    const { source, target, data } = edge
    const opacity = this.edgeOpacity(edge, focusId)
    const px = 1 / view.scale // one screen pixel in world units
    const middle = this.edgeMidpoint(edge)
    // A quadratic curve passes through its midpoint when the control point is twice as far out.
    const control = {
      x: middle.x * 2 - (source.x + target.x) / 2,
      y: middle.y * 2 - (source.y + target.y) / 2,
    }
    const directed = data.kind !== "mention"
    const tip = directed ? this.boundaryPoint(target, control, 3 * px) : target

    ctx.beginPath()
    ctx.moveTo(source.x, source.y)
    ctx.quadraticCurveTo(control.x, control.y, tip.x, tip.y)
    if (data.kind === "mention") {
      ctx.strokeStyle = palette.muted
      ctx.globalAlpha = opacity * (focusId && opacity === 1 ? 0.7 : 0.35)
      ctx.lineWidth = 1.25 * px
      ctx.lineCap = "round"
      ctx.setLineDash([0.1 * px, 4 * px])
    } else if (data.kind === "supersedes") {
      ctx.strokeStyle = palette.supersedes
      ctx.globalAlpha = opacity * 0.85
      ctx.lineWidth = 1.5 * px
      ctx.setLineDash([6 * px, 4 * px])
    } else {
      ctx.strokeStyle = palette.muted
      ctx.globalAlpha = opacity * (edge.expired ? 0.4 : 0.85)
      ctx.lineWidth = 1.25 * px
    }
    ctx.stroke()
    ctx.setLineDash([])
    ctx.lineCap = "butt"

    if (directed) {
      const angle = Math.atan2(tip.y - control.y, tip.x - control.x)
      const size = 7 * px
      ctx.beginPath()
      ctx.moveTo(tip.x, tip.y)
      ctx.lineTo(tip.x - size * Math.cos(angle - 0.42), tip.y - size * Math.sin(angle - 0.42))
      ctx.lineTo(tip.x - size * Math.cos(angle + 0.42), tip.y - size * Math.sin(angle + 0.42))
      ctx.closePath()
      ctx.fillStyle = ctx.strokeStyle
      ctx.fill()
    }
  }

  /** Where a line from `from` to the node's center crosses the node's outline. */
  private boundaryPoint(node: SceneNode, from: { x: number; y: number }, gap: number): { x: number; y: number } {
    const dx = from.x - node.x
    const dy = from.y - node.y
    const length = Math.hypot(dx, dy) || 1
    const reach =
      node.data.kind === "memory"
        ? node.halfWidth
        : Math.min(node.halfWidth / (Math.abs(dx / length) || 1e-6), node.halfHeight / (Math.abs(dy / length) || 1e-6))
    const distance = Math.min(reach + gap, length)
    return { x: node.x + (dx / length) * distance, y: node.y + (dy / length) * distance }
  }

  private drawMemory(node: SceneNode) {
    if (node.data.kind !== "memory") return
    const { context: ctx, palette } = this
    const color = palette.kinds[node.data.memory_kind] ?? palette.muted
    const px = 1 / this.view.scale

    ctx.beginPath()
    ctx.arc(node.x, node.y, node.halfWidth, 0, Math.PI * 2)
    // An opaque base hides the edges that run underneath.
    ctx.globalAlpha = 1
    ctx.fillStyle = palette.background
    ctx.fill()
    if (node.data.is_superseded) {
      ctx.globalAlpha = node.opacity * 0.8
      ctx.strokeStyle = color
      ctx.lineWidth = 1.5
      ctx.setLineDash([3, 3])
      ctx.stroke()
      ctx.setLineDash([])
    } else {
      ctx.globalAlpha = node.opacity
      ctx.fillStyle = color
      ctx.fill()
    }
    if (node.id === this.hoveredId || node.id === this.selectedId) this.drawFocusRing(node, px)
  }

  private drawEntity(node: SceneNode) {
    if (node.data.kind !== "entity") return
    const { context: ctx, palette } = this
    const left = node.x - node.halfWidth
    const px = 1 / this.view.scale

    ctx.beginPath()
    ctx.roundRect(left, node.y - node.halfHeight, node.halfWidth * 2, PILL_HEIGHT, node.halfHeight)
    ctx.globalAlpha = 1
    ctx.fillStyle = palette.background
    ctx.fill()
    ctx.globalAlpha = node.opacity
    ctx.fillStyle = palette.card
    ctx.fill()
    ctx.strokeStyle = palette.border
    ctx.lineWidth = 1
    ctx.stroke()

    ctx.save()
    ctx.translate(left + 9, node.y - PILL_ICON / 2)
    ctx.scale(PILL_ICON / 24, PILL_ICON / 24)
    ctx.strokeStyle = palette.muted
    ctx.lineWidth = 2
    ctx.lineCap = "round"
    ctx.lineJoin = "round"
    ctx.stroke(GLYPHS[entityGroup(node.data.entity_type)])
    ctx.restore()

    ctx.font = `500 12px ${FONT_FAMILY}`
    ctx.textAlign = "left"
    ctx.textBaseline = "middle"
    ctx.fillStyle = palette.foreground
    ctx.fillText(node.label, left + PILL_ICON + 14, node.y + 0.5)
    if (node.id === this.hoveredId || node.id === this.selectedId) this.drawFocusRing(node, px)
  }

  private drawFocusRing(node: SceneNode, px: number) {
    const { context: ctx } = this
    const inset = 3 * px
    ctx.beginPath()
    ctx.roundRect(
      node.x - node.halfWidth - inset,
      node.y - node.halfHeight - inset,
      (node.halfWidth + inset) * 2,
      (node.halfHeight + inset) * 2,
      node.halfHeight + inset,
    )
    ctx.globalAlpha = 1
    ctx.strokeStyle = this.palette.foreground
    ctx.lineWidth = 1.5 * px
    ctx.stroke()
  }

  /** Labels stay at a constant screen size and are skipped where they would collide. */
  private drawLabels(focusId: string | null, ids: Set<string> | null, width: number, height: number) {
    const { context: ctx, palette, view } = this
    const occupied: { left: number; top: number; right: number; bottom: number }[] = this.nodes.map((node) => ({
      left: (node.x - node.halfWidth) * view.scale + view.x,
      right: (node.x + node.halfWidth) * view.scale + view.x,
      top: (node.y - node.halfHeight) * view.scale + view.y,
      bottom: (node.y + node.halfHeight) * view.scale + view.y,
    }))

    const place = (text: string, x: number, y: number, opacity: number) => {
      if (x < -120 || x > width + 120 || y < -20 || y > height + 20) return
      const half = ctx.measureText(text).width / 2 + 3
      const box = { left: x - half, right: x + half, top: y - 7, bottom: y + 7 }
      const collides = occupied.some(
        (o) => box.left < o.right && box.right > o.left && box.top < o.bottom && box.bottom > o.top,
      )
      if (collides) return
      occupied.push(box)
      ctx.globalAlpha = opacity
      ctx.strokeText(text, x, y)
      ctx.fillText(text, x, y)
    }

    ctx.textAlign = "center"
    ctx.textBaseline = "middle"
    ctx.lineJoin = "round"
    ctx.lineWidth = 4
    ctx.strokeStyle = palette.background // halo that keeps text legible over lines

    // Predicates first: they carry the meaning of an edge.
    ctx.font = `500 10px ${FONT_FAMILY}`
    ctx.fillStyle = palette.muted
    for (const edge of this.edges) {
      if (edge.data.kind !== "relation") continue
      const opacity = this.edgeOpacity(edge, focusId)
      const focused = focusId !== null && opacity === 1
      if (opacity < 0.9 || (view.scale < 0.7 && !focused)) continue
      const middle = this.edgeMidpoint(edge)
      place(edge.data.label, middle.x * view.scale + view.x, middle.y * view.scale + view.y, edge.expired ? 0.6 : 1)
    }

    ctx.font = `400 11px ${FONT_FAMILY}`
    ctx.fillStyle = palette.foreground
    const memories = this.nodes
      .filter((node) => node.data.kind === "memory" && node.opacity > 0.9)
      .sort((a, b) => b.halfWidth - a.halfWidth) // most important first
    for (const node of memories) {
      const emphasized = ids?.has(node.id) ?? false
      if (view.scale < 0.75 && !emphasized) continue
      const y = (node.y + node.halfHeight) * view.scale + view.y + 11
      const superseded = node.data.kind === "memory" && node.data.is_superseded
      place(node.label, node.x * view.scale + view.x, y, superseded ? 0.55 : 0.85)
    }
  }
}
