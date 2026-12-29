import { useEffect, useMemo, useRef, useState, type FormEvent } from "react"
import { Maximize, Minus, Plus, RotateCcw, Search, X } from "lucide-react"
import { toast } from "sonner"
import EntityInspector from "@/components/memory/EntityInspector"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from "@/components/ui/input-group"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { useIsMobile } from "@/hooks/use-mobile"
import { KIND_LABELS, toOptions } from "@/lib/memories"
import { MemoryGraphScene, type HoverInfo } from "@/lib/memory-graph/scene"
import { ENTITY_GROUPS, KIND_COLOR_VARS } from "@/lib/memory-graph/style"
import { cn, pluralize } from "@/lib/utils"
import type { EntityGraphNode, GraphNode, MemoryGraph } from "@/types"

interface MemoryGraphViewProps {
  onMemoryClick: (memoryId: string) => void
  /** Changes whenever memories were edited, so the graph refetches. */
  refreshKey: number
}

function visibleGraph(graph: MemoryGraph, showEntities: boolean, showSuperseded: boolean) {
  const hidden = new Set(
    graph.nodes
      .filter((n) => (n.kind === "entity" ? !showEntities : !showSuperseded && n.is_superseded))
      .map((n) => n.id),
  )
  const edges = graph.edges.filter(
    (e) =>
      !hidden.has(e.source) && !hidden.has(e.target) &&
      // A relation goes away with the memory that stated it.
      !(e.memory_id && hidden.has(`mem:${e.memory_id}`)),
  )
  // Entities known only from hidden memories would be left floating with no connections.
  const wasLinked = new Set(graph.edges.flatMap((e) => [e.source, e.target]))
  const isLinked = new Set(edges.flatMap((e) => [e.source, e.target]))
  const nodes = graph.nodes.filter(
    (n) => !hidden.has(n.id) && !(n.kind === "entity" && wasLinked.has(n.id) && !isLinked.has(n.id)),
  )
  return { nodes, edges }
}

function matchesQuery(node: GraphNode, query: string): boolean {
  const extra = node.kind === "entity" ? node.aliases : node.tags
  return [node.label, ...extra].some((text) => text.toLowerCase().includes(query))
}

function ToggleSwitch({ label, checked, onChange }: { label: string; checked: boolean; onChange: (on: boolean) => void }) {
  return (
    <Label className="cursor-pointer gap-1.5 text-xs font-normal">
      <Switch size="sm" checked={checked} onCheckedChange={onChange} />
      {label}
    </Label>
  )
}

export default function MemoryGraphView({ onMemoryClick, refreshKey }: MemoryGraphViewProps) {
  const isMobile = useIsMobile()
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const sceneRef = useRef<MemoryGraphScene | null>(null)
  const onMemoryClickRef = useRef(onMemoryClick)
  const [graph, setGraph] = useState<MemoryGraph | null>(null)
  const [hasFailed, setHasFailed] = useState(false)
  const [showEntities, setShowEntities] = useState(true)
  const [showSuperseded, setShowSuperseded] = useState(true)
  const [showMentions, setShowMentions] = useState(true)
  const [query, setQuery] = useState("")
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [hover, setHover] = useState<HoverInfo | null>(null)

  const visible = useMemo(
    () => graph && visibleGraph(graph, showEntities, showSuperseded),
    [graph, showEntities, showSuperseded],
  )
  const matches = useMemo(() => {
    const normalized = query.trim().toLowerCase()
    return normalized && visible ? visible.nodes.filter((node) => matchesQuery(node, normalized)) : null
  }, [visible, query])
  const selectedEntity = visible?.nodes.find(
    (node): node is EntityGraphNode => node.id === selectedId && node.kind === "entity",
  )
  const isEmpty = graph !== null && graph.nodes.length === 0

  useEffect(() => {
    onMemoryClickRef.current = onMemoryClick
  }, [onMemoryClick])

  useEffect(() => {
    let cancelled = false
    async function loadGraph() {
      try {
        const response = await fetch("/api/memory/graph", { credentials: "include" })
        if (!response.ok) throw new Error("Failed to load graph")
        const data: MemoryGraph = await response.json()
        if (!cancelled) {
          setGraph(data)
          setHasFailed(false)
        }
      } catch {
        if (!cancelled) {
          setHasFailed(true)
          toast.error("Failed to load the memory graph")
        }
      }
    }
    loadGraph()
    return () => { cancelled = true }
  }, [refreshKey])

  useEffect(() => {
    if (!canvasRef.current) return
    const scene = new MemoryGraphScene(canvasRef.current, {
      onNodeClick: (node) => {
        if (node.kind === "memory") onMemoryClickRef.current(node.memory_id)
        else setSelectedId((current) => (current === node.id ? null : node.id))
      },
      onBackgroundClick: () => setSelectedId(null),
      onHover: setHover,
    })
    sceneRef.current = scene
    return () => {
      scene.destroy()
      sceneRef.current = null
    }
  }, [])

  useEffect(() => {
    if (visible) sceneRef.current?.setGraph(visible.nodes, visible.edges)
  }, [visible])
  useEffect(() => sceneRef.current?.setShowMentions(showMentions), [showMentions])
  useEffect(() => sceneRef.current?.setSelected(selectedId), [selectedId])
  useEffect(() => sceneRef.current?.setSearchMatches(matches && new Set(matches.map((node) => node.id))), [matches])

  useEffect(() => {
    if (!selectedId) return
    // On window, because following a relation unmounts the focused button and drops focus to <body>.
    function handleKeyDown(event: KeyboardEvent) {
      // An open dialog marks the event as handled; Escape should only close that.
      if (event.key === "Escape" && !event.defaultPrevented) setSelectedId(null)
    }
    window.addEventListener("keydown", handleKeyDown)
    return () => window.removeEventListener("keydown", handleKeyDown)
  }, [selectedId])

  function handleSearchSubmit(event: FormEvent) {
    event.preventDefault()
    // An entity is usually what a name search is after, and it leads to its memories.
    const first = matches?.find((node) => node.kind === "entity") ?? matches?.[0]
    if (!first) return
    if (first.kind === "entity") {
      showEntity(first.id)
      return
    }
    sceneRef.current?.centerOn(first.id)
    onMemoryClick(first.memory_id)
  }

  function showEntity(id: string) {
    setSelectedId(id)
    // On phones the inspector covers the lower half, so center in what's left above it.
    sceneRef.current?.centerOn(id, isMobile ? 0.22 : 0.5)
  }

  function handleSelectEntity(id: string) {
    setQuery("")
    showEntity(id)
  }

  function handleReset() {
    setQuery("")
    setSelectedId(null)
    sceneRef.current?.reset()
  }

  const controls = [
    { label: "Zoom in", icon: Plus, onClick: () => sceneRef.current?.zoomBy(1.35) },
    { label: "Zoom out", icon: Minus, onClick: () => sceneRef.current?.zoomBy(1 / 1.35) },
    { label: "Fit to view", icon: Maximize, onClick: () => sceneRef.current?.fit() },
    { label: "Reset layout", icon: RotateCcw, onClick: handleReset },
  ]

  return (
    <div className="flex h-[calc(100dvh-7.5rem)] min-h-[28rem] flex-col overflow-hidden rounded-xl border bg-background/40 backdrop-blur-xl">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b px-3 py-2">
        <form role="search" className="w-full sm:w-60" onSubmit={handleSearchSubmit}>
          <InputGroup className="h-8">
            <InputGroupAddon><Search /></InputGroupAddon>
            <InputGroupInput
              className="text-sm"
              placeholder="Find in graph"
              aria-label="Find in graph"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            {query && (
              <InputGroupAddon align="inline-end">
                <span className="text-xs tabular-nums" role="status">{matches?.length ?? 0}</span>
                <InputGroupButton size="icon-xs" aria-label="Clear" onClick={() => setQuery("")}><X /></InputGroupButton>
              </InputGroupAddon>
            )}
          </InputGroup>
        </form>
        <ToggleSwitch label="Entities" checked={showEntities} onChange={setShowEntities} />
        <ToggleSwitch label="Superseded" checked={showSuperseded} onChange={setShowSuperseded} />
        <ToggleSwitch label="Mentions" checked={showMentions} onChange={setShowMentions} />
        {graph && (
          <div className="flex flex-wrap gap-1.5 sm:ml-auto">
            <Badge variant="outline" className="font-normal tabular-nums">{pluralize(graph.stats.memories, "memory", "memories")}</Badge>
            <Badge variant="outline" className="font-normal tabular-nums">{pluralize(graph.stats.entities, "entity", "entities")}</Badge>
            <Badge variant="outline" className="font-normal tabular-nums">{pluralize(graph.stats.edges, "edge")}</Badge>
          </div>
        )}
      </div>

      <div className="relative min-h-0 flex-1">
        <canvas
          ref={canvasRef}
          role="img"
          aria-label="Graph of your memories and the people, places, and things they mention. Use the search field to find and open items."
          className="absolute inset-0 size-full cursor-grab touch-none select-none"
        />

        {!graph && !hasFailed && (
          <div className="absolute inset-0 flex items-center justify-center gap-6" role="status" aria-label="Loading graph">
            <Skeleton className="size-8 rounded-full" />
            <Skeleton className="h-7 w-24 rounded-full" />
            <Skeleton className="size-6 rounded-full" />
          </div>
        )}
        {(isEmpty || (!graph && hasFailed)) && (
          <div className="absolute inset-0 flex items-center justify-center p-6 text-center text-muted-foreground">
            {isEmpty ? "No graph yet. It grows as you chat and log memories." : "The graph couldn't be loaded."}
          </div>
        )}

        {hover && (
          <div
            className={cn(
              "pointer-events-none absolute z-10 w-max max-w-64 -translate-x-1/2 rounded-md bg-foreground px-3 py-1.5 text-xs text-background",
              !hover.below && "-translate-y-full",
            )}
            style={{ left: hover.x, top: hover.y }}
          >
            <p>{hover.node.label}</p>
            <p className="mt-0.5 opacity-70">
              {hover.node.kind === "memory"
                ? `${KIND_LABELS[hover.node.memory_kind]}, importance ${hover.node.importance_score.toFixed(1)}${hover.node.is_superseded ? ", replaced" : ""}`
                : <span className="capitalize">{hover.node.entity_type}</span>}
            </p>
          </div>
        )}

        <div className="pointer-events-none absolute bottom-3 left-3 hidden flex-col gap-1.5 text-xs text-muted-foreground md:flex">
          <div className="flex gap-3">
            {toOptions(KIND_LABELS).map(({ value, label }) => (
              <span key={value} className="inline-flex items-center gap-1.5">
                <span className="size-2.5 rounded-full" style={{ backgroundColor: `var(${KIND_COLOR_VARS[value]})` }} />
                {label}
              </span>
            ))}
            <span className="inline-flex items-center gap-1.5">
              <span className="size-2.5 rounded-full border border-dashed border-muted-foreground" />
              Superseded
            </span>
          </div>
          <div className="flex gap-3">
            {Object.values(ENTITY_GROUPS).map(({ label, icon: Icon }) => (
              <span key={label} className="inline-flex items-center gap-1.5"><Icon className="size-3" />{label}</span>
            ))}
          </div>
        </div>

        <div className={cn("absolute right-3 bottom-3 gap-1", selectedEntity ? "hidden sm:flex" : "flex")}>
          {controls.map(({ label, icon: Icon, onClick }) => (
            <Tooltip key={label}>
              <TooltipTrigger asChild>
                <Button variant="outline" size="icon-sm" className="cursor-pointer bg-background dark:bg-background" aria-label={label} onClick={onClick}>
                  <Icon />
                </Button>
              </TooltipTrigger>
              <TooltipContent>{label}</TooltipContent>
            </Tooltip>
          ))}
        </div>

        {selectedEntity && graph && (
          <EntityInspector
            key={selectedEntity.id}
            entity={selectedEntity}
            graph={graph}
            onSelectEntity={handleSelectEntity}
            onSelectMemory={onMemoryClick}
            onClose={() => setSelectedId(null)}
          />
        )}
      </div>
    </div>
  )
}
