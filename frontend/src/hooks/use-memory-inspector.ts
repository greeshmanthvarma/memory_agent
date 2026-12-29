import { useCallback, useRef, useState } from "react"
import { toast } from "sonner"
import type { Memory } from "@/types"

/** State for a MemoryDialog that can be opened from just a memory id. */
export function useMemoryInspector() {
  const [memory, setMemory] = useState<Memory | null>(null)
  const [open, setOpen] = useState(false)
  const latestRequestRef = useRef<string | null>(null)

  const inspect = useCallback((target: Memory) => {
    latestRequestRef.current = target.id
    setMemory(target)
    setOpen(true)
  }, [])

  const inspectById = useCallback(
    async (memoryId: string) => {
      latestRequestRef.current = memoryId
      try {
        const response = await fetch(`/api/memory/${memoryId}`, { credentials: "include" })
        if (response.status === 404) {
          toast.info("This memory no longer exists")
          return
        }
        if (!response.ok) throw new Error("Failed to load memory")
        const data: Memory = await response.json()
        // Ignore a slow response if another memory was clicked meanwhile.
        if (latestRequestRef.current === memoryId) inspect(data)
      } catch {
        toast.error("Failed to load memory")
      }
    },
    [inspect],
  )

  return { memory, open, setOpen, inspect, inspectById }
}
