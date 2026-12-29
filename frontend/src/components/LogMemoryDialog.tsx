import { GlassDialog, GlassDialogContent, GlassDialogHeader, GlassDialogTitle, GlassDialogDescription, GlassDialogFooter } from "@/components/ui/glass-dialog"
import OptionTabs from "@/components/OptionTabs"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { useState } from "react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { CATEGORY_LABELS, KIND_LABELS, parseTags, toOptions, type Option } from "@/lib/memories"
import type { CreateMemoryResponse, MemoryCategory, MemoryKind } from "@/types"

const CATEGORY_OPTIONS: Option<MemoryCategory | "none">[] = [
  { value: "none", label: "None" },
  ...toOptions(CATEGORY_LABELS),
]
// "Auto" lets the backend pick: episodic for events, semantic otherwise.
const KIND_OPTIONS: Option<MemoryKind | "auto">[] = [
  { value: "auto", label: "Auto" },
  ...toOptions(KIND_LABELS),
]

interface LogMemoryDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

export default function LogMemoryDialog({ open, onOpenChange }: LogMemoryDialogProps) {
  const [memory, setMemory] = useState("")
  const [category, setCategory] = useState<MemoryCategory | "none">("none")
  const [kind, setKind] = useState<MemoryKind | "auto">("auto")
  const [tags, setTags] = useState("")
  const [isLoading, setIsLoading] = useState(false)

  function resetForm() {
    setMemory("")
    setCategory("none")
    setKind("auto")
    setTags("")
  }

  async function handleSaveMemory() {
    if (!memory.trim()) {
      toast.error('Please enter a memory')
      return
    }
    setIsLoading(true)
    try {
      const response = await fetch('/api/memory/create', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          content: memory.trim(),
          memory_type: 'explicit',
          memory_category: category === 'none' ? null : category,
          kind: kind === 'auto' ? null : kind,
          tags: parseTags(tags),
        }),
        credentials: 'include',
      })
      if (response.ok) {
        const data: CreateMemoryResponse = await response.json()
        if (data.is_duplicate) {
          toast.info(data.duplicate_type === 'exact' ? 'Memory already exists (exact match found)' : 'Similar memory already exists')
        } else {
          toast.success('Memory saved successfully')
        }
        resetForm()
        onOpenChange(false)
      } else {
        const errorData = await response.json().catch(() => ({}))
        toast.error((errorData as { detail?: string }).detail || 'Failed to save memory')
      }
    } catch {
      toast.error('Failed to save memory')
    } finally {
      setIsLoading(false)
    }
  }

  const handleClose = () => {
    resetForm()
    onOpenChange(false)
  }

  return (
    <GlassDialog open={open} onOpenChange={onOpenChange}>
      <GlassDialogContent>
        <GlassDialogHeader>
          <GlassDialogTitle>Log Memory</GlassDialogTitle>
          <GlassDialogDescription className="sr-only">
            Enter a memory to save. It will be checked for duplicates before saving.
          </GlassDialogDescription>
        </GlassDialogHeader>
        <div className="flex flex-col gap-4 py-4">
          <Textarea
            placeholder="Describe your memory..."
            value={memory}
            onChange={(e) => setMemory(e.target.value)}
            aria-label="Memory"
            className="min-h-[120px]"
          />
          <OptionTabs stacked label="Category" value={category} options={CATEGORY_OPTIONS} onChange={setCategory} />
          <OptionTabs stacked label="Kind" value={kind} options={KIND_OPTIONS} onChange={setKind} />
          <div className="flex flex-col gap-2">
            <Label htmlFor="memory-tags">Tags</Label>
            <Input
              id="memory-tags"
              placeholder="food, travel"
              value={tags}
              onChange={(e) => setTags(e.target.value)}
            />
          </div>
        </div>
        <GlassDialogFooter>
          <Button variant="outline" onClick={handleClose} disabled={isLoading} className="cursor-pointer">
            Cancel
          </Button>
          <Button onClick={handleSaveMemory} disabled={isLoading || !memory.trim()} className="cursor-pointer">
            {isLoading ? 'Saving...' : 'Save Memory'}
          </Button>
        </GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>
  )
}
