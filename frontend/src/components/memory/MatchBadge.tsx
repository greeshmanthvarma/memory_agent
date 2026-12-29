import { Waypoints } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { matchScore } from "@/lib/memories"
import type { MemoryMatch } from "@/types"

/** Search score, plus how the memory was found if it came through the graph. */
export default function MatchBadge({ match }: { match: MemoryMatch }) {
  return (
    <span className="inline-flex items-center gap-1">
      <Badge
        variant="outline"
        className="h-4 px-1.5 text-[10px] tabular-nums"
        title={match.via_graph ? "Linked to a matching memory" : `Similarity ${match.similarity.toFixed(2)}`}
      >
        Match {matchScore(match).toFixed(2)}
      </Badge>
      {match.via_graph && (
        <Badge variant="secondary" className="h-4 px-1.5 text-[10px]">
          <Waypoints />
          graph
        </Badge>
      )}
    </span>
  )
}
