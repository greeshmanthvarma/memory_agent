import { Waypoints } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { relevanceScore } from "@/lib/runs"
import type { RetrievedMemorySummary } from "@/types"

interface MemoryCitationsProps {
  memories: RetrievedMemorySummary[]
  onSelect: (memoryId: string) => void
}

export default function MemoryCitations({ memories, onSelect }: MemoryCitationsProps) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {memories.map((memory) => (
        <Tooltip key={memory.id}>
          <TooltipTrigger asChild>
            <Button
              variant="outline"
              size="xs"
              className="h-7 max-w-full cursor-pointer rounded-full px-2.5 font-normal sm:max-w-72"
              onClick={() => onSelect(memory.id)}
            >
              <span className="truncate">{memory.content}</span>
              {memory.via_graph && (
                <Badge variant="secondary" className="h-4 px-1.5 text-[10px]">
                  <Waypoints />
                  graph
                </Badge>
              )}
              <span className="text-muted-foreground tabular-nums">{relevanceScore(memory).toFixed(2)}</span>
            </Button>
          </TooltipTrigger>
          <TooltipContent className="max-w-xs">
            <p>{memory.content}</p>
            <p className="mt-1 opacity-70">
              {memory.via_graph
                ? "Found by following entity links from a matching memory"
                : "Relevance to the search query"}
            </p>
          </TooltipContent>
        </Tooltip>
      ))}
    </div>
  )
}
