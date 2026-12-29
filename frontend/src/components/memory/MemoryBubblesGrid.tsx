import MemoryBubble from "./MemoryBubble"
import type { Memory, MemoryMatch } from "@/types"

interface MemoryBubblesGridProps {
  memories: Memory[]
  matches?: Map<string, MemoryMatch>
  onMemoryClick: (memory: Memory) => void
}

export default function MemoryBubblesGrid({ memories, matches, onMemoryClick }: MemoryBubblesGridProps) {
  return (
    <div className="grid grid-cols-3 sm:grid-cols-4 md:grid-cols-5 lg:grid-cols-6 xl:grid-cols-7 gap-2 mt-10">
      {memories.map(memory => (
        <MemoryBubble key={memory.id} memory={memory} match={matches?.get(memory.id)} onClick={() => onMemoryClick(memory)} />
      ))}
    </div>
  )
}
