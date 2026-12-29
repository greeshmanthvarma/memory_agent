import {
  GlassDialog,
  GlassDialogContent,
  GlassDialogFooter,
  GlassDialogHeader,
  GlassDialogTitle,
} from "@/components/ui/glass-dialog"
import { Button } from "@/components/ui/button"
import { useEffect, useState } from "react"
import { toast } from "sonner"
import { Undo2, Loader2 } from "lucide-react"
import type { MutationQueueItem, Memory } from "@/types"

interface ViewMemoryChangesDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  memoryUpdate: MutationQueueItem | null
  onDiscarded?: (jobId: string) => void
}

export default function ViewMemoryChangesDialog({
  open,
  onOpenChange,
  memoryUpdate,
  onDiscarded,
}: ViewMemoryChangesDialogProps) {
  const [oldMemories, setOldMemories] = useState<Partial<Memory>[]>([])
  const [newMemories, setNewMemories] = useState<Partial<Memory>[]>([])
  const [loading, setLoading] = useState(false)
  const [isDiscarding, setIsDiscarding] = useState(false)
  const [discarded, setDiscarded] = useState(false)

  useEffect(() => {
    setDiscarded(memoryUpdate?.status === "discarded")
  }, [memoryUpdate, open])

  useEffect(() => {
    if (!memoryUpdate || !open) return
    let cancelled = false

    async function load() {
      setLoading(true)
      setOldMemories([])
      setNewMemories([])
      try {
        const payload = memoryUpdate!.payload
        const beforeIds =
          memoryUpdate!.before_memory_ids && memoryUpdate!.before_memory_ids.length > 0
            ? memoryUpdate!.before_memory_ids
            : payload?.target_memory_ids ?? []
        const afterIds = memoryUpdate!.after_memory_ids ?? []

        const oldList: Partial<Memory>[] = []
        for (const id of beforeIds) {
          const res = await fetch(`/api/memory/${id}`, { credentials: "include" })
          if (res.ok) oldList.push(await res.json())
        }
        if (cancelled) return
        setOldMemories(oldList)

        const resolvedAfterIds =
          afterIds.length > 0
            ? afterIds
            : [...new Set(oldList.map((m) => m.superseded_by_id).filter((id): id is string => Boolean(id)))]

        const newList: Partial<Memory>[] = []
        for (const id of resolvedAfterIds) {
          const res = await fetch(`/api/memory/${id}`, { credentials: "include" })
          if (res.ok) newList.push(await res.json())
        }

        if (newList.length === 0 && payload?.memory_content) {
          newList.push({ id: undefined, content: payload.memory_content })
        }

        if (cancelled) return
        setNewMemories(newList)
      } catch (err) {
        console.error("Error fetching memories:", err)
        toast.error("Failed to load memory changes")
      } finally {
        if (!cancelled) setLoading(false)
      }
    }

    load()
    return () => {
      cancelled = true
    }
  }, [memoryUpdate, open])

  async function handleDiscard() {
    if (!memoryUpdate?.id) return
    setIsDiscarding(true)
    try {
      const response = await fetch(`/api/memory/mutation-queue/${memoryUpdate.id}/discard`, {
        method: "POST",
        credentials: "include",
      })
      if (!response.ok) {
        const err = await response.json().catch(() => ({}))
        throw new Error((err as { detail?: string }).detail || "Failed to undo memory change")
      }
      setDiscarded(true)
      toast.success("Memory change undone and previous state restored")
      onDiscarded?.(memoryUpdate.id)
      onOpenChange(false)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Failed to undo memory change")
    } finally {
      setIsDiscarding(false)
    }
  }

  const canDiscard =
    Boolean(memoryUpdate?.id) &&
    memoryUpdate?.status === "done" &&
    !discarded &&
    memoryUpdate?.payload?.action !== "none"

  return (
    <GlassDialog open={open} onOpenChange={onOpenChange}>
      <GlassDialogContent>
        <GlassDialogHeader>
          <GlassDialogTitle>Memory Change</GlassDialogTitle>
        </GlassDialogHeader>
        {loading ? (
          <p className="text-muted-foreground">Loading changes…</p>
        ) : discarded ? (
          <div className="flex flex-col gap-2">
            <h3 className="text-lg font-medium">Change Undone</h3>
            <p className="text-sm text-muted-foreground">
              This memory update has been rolled back and prior memories were restored.
            </p>
          </div>
        ) : memoryUpdate?.payload?.action === "create" ? (
          <div className="flex flex-col gap-2">
            <h3 className="text-lg font-medium">New Memory</h3>
            <p className="text-sm text-muted-foreground">
              {newMemories[0]?.content ?? memoryUpdate?.payload?.memory_content}
            </p>
          </div>
        ) : memoryUpdate?.payload?.action === "update" || memoryUpdate?.payload?.action === "merge" ? (
          <div className="grid grid-cols-2 gap-4">
            <div className="flex flex-col gap-2">
              <h3 className="text-lg font-medium">Before</h3>
              <ul className="list-disc list-inside space-y-1 text-sm">
                {oldMemories.map((memory, i) => (
                  <li key={memory.id ?? i}>{memory.content}</li>
                ))}
                {oldMemories.length === 0 && <li className="text-muted-foreground">—</li>}
              </ul>
            </div>
            <div className="flex flex-col gap-2">
              <h3 className="text-lg font-medium">After</h3>
              <ul className="list-disc list-inside space-y-1 text-sm">
                {newMemories.map((memory, i) => (
                  <li key={memory.id ?? i}>{memory.content}</li>
                ))}
                {newMemories.length === 0 && <li className="text-muted-foreground">—</li>}
              </ul>
            </div>
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            <h3 className="text-lg font-medium">No changes</h3>
            <p className="text-sm text-muted-foreground">No changes were made to the memory</p>
          </div>
        )}
        {canDiscard && (
          <GlassDialogFooter className="mt-4">
            <Button
              variant="outline"
              onClick={handleDiscard}
              disabled={isDiscarding || loading}
              className="cursor-pointer"
            >
              {isDiscarding ? (
                <>
                  <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                  Undoing…
                </>
              ) : (
                <>
                  <Undo2 className="w-4 h-4 mr-2" />
                  Undo Change
                </>
              )}
            </Button>
          </GlassDialogFooter>
        )}
      </GlassDialogContent>
    </GlassDialog>
  )
}
