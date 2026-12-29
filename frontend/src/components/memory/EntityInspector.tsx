import { useMemo } from "react"
import { ArrowLeft, ArrowRight, X } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Separator } from "@/components/ui/separator"
import { ENTITY_GROUPS, entityGroup } from "@/lib/memory-graph/style"
import type { EntityGraphNode, MemoryGraph, MemoryGraphNode } from "@/types"

interface EntityInspectorProps {
  entity: EntityGraphNode
  graph: MemoryGraph
  onSelectEntity: (entityNodeId: string) => void
  onSelectMemory: (memoryId: string) => void
  onClose: () => void
}

export default function EntityInspector({
  entity, graph, onSelectEntity, onSelectMemory, onClose,
}: EntityInspectorProps) {
  const { relations, memories } = useMemo(() => {
    const byId = new Map(graph.nodes.map((node) => [node.id, node]))
    const touching = graph.edges.filter((edge) => edge.source === entity.id || edge.target === entity.id)
    return {
      relations: touching
        .filter((edge) => edge.kind === "relation")
        .map((edge) => ({
          edge,
          outgoing: edge.source === entity.id,
          other: byId.get(edge.source === entity.id ? edge.target : edge.source),
        })),
      memories: touching
        .filter((edge) => edge.kind === "mention")
        .map((edge) => byId.get(edge.source))
        .filter((node): node is MemoryGraphNode => node?.kind === "memory"),
    }
  }, [entity, graph])
  const { icon: Icon } = ENTITY_GROUPS[entityGroup(entity.entity_type)]

  return (
    <Card
      role="region"
      aria-label={`Details for ${entity.label}`}
      className="absolute inset-x-3 bottom-3 max-h-[55%] animate-in gap-4 overflow-y-auto bg-card/95 py-4 backdrop-blur-xl duration-200 fade-in-0 slide-in-from-bottom-2 motion-reduce:animate-none sm:inset-x-auto sm:top-3 sm:right-3 sm:bottom-auto sm:max-h-[calc(100%-4.5rem)] sm:w-72 sm:slide-in-from-right-2 sm:slide-in-from-bottom-0"
    >
      <CardHeader className="gap-1.5 px-4">
        <CardTitle className="flex items-center gap-2 leading-snug">
          <Icon className="size-4 shrink-0 text-muted-foreground" />
          <span className="min-w-0 break-words">{entity.label}</span>
        </CardTitle>
        <CardDescription className="flex flex-wrap items-center gap-1.5 text-xs">
          <Badge variant="outline" className="capitalize">{entity.entity_type}</Badge>
          {entity.aliases.length > 0 && <span>Also known as {entity.aliases.join(", ")}</span>}
        </CardDescription>
        <CardAction>
          <Button variant="ghost" size="icon-xs" className="cursor-pointer" onClick={onClose} aria-label="Close details">
            <X />
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="space-y-4 px-4">
        {relations.length > 0 && (
          <section className="space-y-1">
            <h4 className="text-xs font-medium text-muted-foreground">Relations</h4>
            <ul className="-mx-2">
              {relations.map(({ edge, outgoing, other }) => other && (
                <li key={edge.id}>
                  <Button
                    variant="ghost"
                    className="h-auto w-full cursor-pointer justify-start gap-2 px-2 py-1.5 font-normal whitespace-normal"
                    onClick={() => onSelectEntity(other.id)}
                  >
                    {outgoing
                      ? <ArrowRight className="size-3.5 text-muted-foreground" aria-label="to" />
                      : <ArrowLeft className="size-3.5 text-muted-foreground" aria-label="from" />}
                    <span className="min-w-0 text-left">
                      <span className="block text-[10px] text-muted-foreground">
                        {edge.label}
                        {edge.valid_to && `, until ${new Date(edge.valid_to).toLocaleDateString("en-US", { month: "short", year: "numeric" })}`}
                      </span>
                      <span className="block text-sm break-words">{other.label}</span>
                    </span>
                  </Button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {relations.length > 0 && memories.length > 0 && <Separator />}
        {memories.length > 0 && (
          <section className="space-y-1">
            <h4 className="text-xs font-medium text-muted-foreground">Memories</h4>
            <ul className="-mx-2">
              {memories.map((memory) => (
                <li key={memory.id}>
                  <Button
                    variant="ghost"
                    className="h-auto w-full cursor-pointer justify-start px-2 py-1.5 text-left font-normal whitespace-normal"
                    onClick={() => onSelectMemory(memory.memory_id)}
                  >
                    <span className={memory.is_superseded ? "line-clamp-2 text-muted-foreground line-through" : "line-clamp-2"}>
                      {memory.label}
                    </span>
                  </Button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {relations.length === 0 && memories.length === 0 && (
          <p className="text-sm text-muted-foreground">Nothing is linked to this yet.</p>
        )}
      </CardContent>
    </Card>
  )
}
