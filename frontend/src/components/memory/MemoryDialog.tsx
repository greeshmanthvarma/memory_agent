import { GlassDialog, GlassDialogContent, GlassDialogHeader, GlassDialogTitle, GlassDialogDescription } from "@/components/ui/glass-dialog"
import { Button } from "@/components/ui/button"
import { useNavigate } from "react-router-dom"
import { useState, useEffect, type ReactNode } from "react"
import { toast } from "sonner"
import OptionTabs from "@/components/OptionTabs"
import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import { Textarea } from "@/components/ui/textarea"
import { AlertDialogDestructive } from "@/components/AlertDialog"
import { CATEGORY_LABELS, KIND_LABELS, parseTags, SOURCE_LABELS, toOptions, TYPE_LABELS, type Option } from "@/lib/memories"
import { pluralize } from "@/lib/utils"
import type { Memory, MemoryCategory, MemoryKind } from "@/types"

const KIND_OPTIONS = toOptions(KIND_LABELS)
const CATEGORY_OPTIONS: Option<MemoryCategory | "none">[] = [
  { value: "none", label: "None" },
  ...toOptions(CATEGORY_LABELS),
]

interface MemoryDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  memory: Memory | null
  fetchMemories: () => void
}

function formatDate(dateString: string | null): string | null {
  if (!dateString) return null
  return new Date(dateString).toLocaleDateString('en-US', {
    year: 'numeric', month: 'long', day: 'numeric',
    hour: '2-digit', minute: '2-digit'
  })
}

function formatDay(dateString: string): string {
  return new Date(dateString).toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' })
}

/** When the fact was true in the world, as opposed to when it was recorded. */
function formatValidity({ valid_from, valid_to }: Memory): string {
  const from = formatDay(valid_from)
  if (!valid_to) return `Since ${from}`
  const to = formatDay(valid_to)
  return from === to ? from : `${from} to ${to}`
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="space-y-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm">{children}</dd>
    </div>
  )
}

export default function MemoryDialog({ open, onOpenChange, memory, fetchMemories }: MemoryDialogProps) {
  const navigate = useNavigate()
  const [isEditing, setIsEditing] = useState(false)
  const [summaryLong, setSummaryLong] = useState(memory?.summary_long ?? '')
  const [memoryContent, setMemoryContent] = useState(memory?.content ?? '')
  const [kind, setKind] = useState<MemoryKind>('semantic')
  const [category, setCategory] = useState<MemoryCategory | 'none'>('none')
  const [tags, setTags] = useState('')
  const [isSaving, setIsSaving] = useState(false)
  const [deleteMemoryOpen, setDeleteMemoryOpen] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [historyLoading, setHistoryLoading] = useState(false)
  const [previousVersions, setPreviousVersions] = useState<Memory[]>([])

  useEffect(() => {
    setIsEditing(false)
    setHistoryOpen(false)
    setHistoryLoading(false)
    setPreviousVersions([])
    if (memory) {
      setSummaryLong(memory.summary_long ?? '')
      setMemoryContent(memory.content ?? '')
      setKind(memory.kind)
      setCategory(memory.memory_category ?? 'none')
      setTags(memory.tags.join(', '))
    }
  }, [memory, open])

  if (!memory) return null

  /** Only changed fields: sending `content` makes the backend recompute the embedding. */
  function buildUpdate(current: Memory): Partial<Memory> {
    const update: Partial<Memory> = {}
    const nextCategory = category === 'none' ? null : category
    const nextTags = parseTags(tags)
    if (memoryContent.trim() !== current.content) update.content = memoryContent.trim()
    if (summaryLong.trim() !== (current.summary_long ?? '')) update.summary_long = summaryLong.trim()
    if (kind !== current.kind) update.kind = kind
    if (nextCategory !== current.memory_category) update.memory_category = nextCategory
    if (nextTags.join() !== current.tags.join()) update.tags = nextTags
    return update
  }

  async function handleSaveChanges() {
    const update = buildUpdate(memory!)
    if (Object.keys(update).length === 0) {
      setIsEditing(false)
      return
    }
    setIsSaving(true)
    try {
      const response = await fetch(`/api/memory/${memory!.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(update),
        credentials: 'include'
      })
      if (!response.ok) throw new Error('Failed to save changes')
      toast.success('Changes saved successfully')
      setIsEditing(false)
      fetchMemories()
      onOpenChange(false)
    } catch {
      toast.error('Failed to save changes')
    } finally {
      setIsSaving(false)
    }
  }

  async function handleDelete(memoryId: string) {
    try {
      const response = await fetch(`/api/memory/${memoryId}`, {
        method: 'DELETE',
        credentials: 'include'
      })
      if (!response.ok) throw new Error('Failed to delete memory')
      toast.success('Memory deleted successfully')
      fetchMemories()
      onOpenChange(false)
    } catch {
      toast.error('Failed to delete memory')
    }
  }

  async function handleViewPreviousVersions() {
    if (!memory) return
    if (historyOpen) {
      setHistoryOpen(false)
      return
    }
    setHistoryLoading(true)
    try {
      const response = await fetch(`/api/memory/${memory.id}/history`, { credentials: 'include' })
      if (!response.ok) throw new Error('Failed to load memory history')
      const versions: Memory[] = await response.json()
      const previous = versions.filter((version) => version.id !== memory.id)
      setPreviousVersions(previous)
      setHistoryOpen(true)
    } catch {
      toast.error('Failed to load previous versions')
    } finally {
      setHistoryLoading(false)
    }
  }

  return (
    <GlassDialog open={open} onOpenChange={onOpenChange}>
      <GlassDialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
        <GlassDialogHeader>
          <GlassDialogTitle className="pr-6 text-lg leading-snug">
            {isEditing ? 'Edit memory' : memory.content}
          </GlassDialogTitle>
          <GlassDialogDescription className="sr-only">
            Memory details including summary, kind, category, tags, and validity
          </GlassDialogDescription>
        </GlassDialogHeader>
        <div className="flex flex-col gap-4 py-2">
          {isEditing ? (
            <>
              <div className="flex flex-col gap-2">
                <Label htmlFor="memory-content">Memory</Label>
                <Textarea id="memory-content" value={memoryContent} onChange={(e) => setMemoryContent(e.target.value)} />
              </div>
              <div className="flex flex-col gap-2">
                <Label htmlFor="memory-summary">Summary</Label>
                <Textarea id="memory-summary" value={summaryLong} onChange={(e) => setSummaryLong(e.target.value)} />
              </div>
              <OptionTabs stacked label="Category" value={category} options={CATEGORY_OPTIONS} onChange={setCategory} />
              <OptionTabs stacked label="Kind" value={kind} options={KIND_OPTIONS} onChange={setKind} />
              <div className="flex flex-col gap-2">
                <Label htmlFor="memory-edit-tags">Tags</Label>
                <Input id="memory-edit-tags" placeholder="food, travel" value={tags} onChange={(e) => setTags(e.target.value)} />
              </div>
            </>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge variant={memory.memory_type === 'explicit' ? 'default' : 'secondary'}>{TYPE_LABELS[memory.memory_type]}</Badge>
                <Badge variant="outline">{KIND_LABELS[memory.kind]}</Badge>
                {memory.memory_category && <Badge variant="outline">{CATEGORY_LABELS[memory.memory_category]}</Badge>}
                {memory.superseded_by_id && <Badge variant="secondary">Replaced by a newer memory</Badge>}
              </div>
              {memory.summary_long && (
                <p className="text-sm leading-relaxed text-muted-foreground">{memory.summary_long}</p>
              )}
              <Separator />
              <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
                <Detail label="Valid">{formatValidity(memory)}</Detail>
                <Detail label="Importance">
                  <span className="tabular-nums">{memory.importance_score.toFixed(1)} / 10</span>
                </Detail>
                <Detail label="Recalled">{pluralize(memory.access_count, 'time')}</Detail>
                <Detail label="Source">
                  {SOURCE_LABELS[memory.source]}
                  {memory.conversation_id ? (
                    <Button
                      variant="link"
                      className="ml-2 h-auto cursor-pointer p-0 text-sm"
                      onClick={() => { navigate(`/app/chat/${memory.conversation_id}`); onOpenChange(false) }}
                    >
                      View
                    </Button>
                  ) : memory.source === 'chat' && memory.memory_type === 'implicit' && (
                    <span className="text-muted-foreground"> (conversation unavailable)</span>
                  )}
                </Detail>
                <Detail label="Recorded">{formatDate(memory.created_at)}</Detail>
                {memory.tags.length > 0 && (
                  <Detail label="Tags">
                    <span className="flex flex-wrap gap-1 pt-0.5">
                      {memory.tags.map((tag) => <Badge key={tag} variant="outline" className="font-normal">{tag}</Badge>)}
                    </span>
                  </Detail>
                )}
              </dl>
            </>
          )}
          <Separator />
          <div className="flex flex-wrap items-center gap-2">
            {isEditing ? (
              <>
                <Button className="cursor-pointer" onClick={handleSaveChanges} disabled={isSaving || !memoryContent.trim()}>
                  {isSaving ? 'Saving...' : 'Save Changes'}
                </Button>
                <Button variant="outline" className="cursor-pointer" onClick={() => setIsEditing(false)} disabled={isSaving}>
                  Cancel
                </Button>
              </>
            ) : (
              <>
                <Button className="cursor-pointer" onClick={() => setIsEditing(true)}>Edit</Button>
                <Button
                  variant="outline"
                  className="cursor-pointer"
                  onClick={handleViewPreviousVersions}
                  disabled={historyLoading}
                >
                  {historyLoading ? 'Loading…' : historyOpen ? 'Hide previous versions' : 'View previous versions'}
                </Button>
                <Button variant="destructive" className="ml-auto cursor-pointer" onClick={() => setDeleteMemoryOpen(true)}>Delete</Button>
              </>
            )}
          </div>
          {historyOpen && (
            <div className="border-t pt-4">
              <h4 className="text-sm font-semibold mb-2 text-muted-foreground">Previous Versions</h4>
              {previousVersions.length === 0 ? (
                <p className="text-sm text-muted-foreground">No previous versions found for this memory.</p>
              ) : (
                <ol className="list-decimal list-inside space-y-2">
                  {previousVersions.map((version) => (
                    <li key={version.id} className="text-sm leading-relaxed">
                      {version.content}
                    </li>
                  ))}
                </ol>
              )}
            </div>
          )}
        </div>
      </GlassDialogContent>
      <AlertDialogDestructive open={deleteMemoryOpen} onOpenChange={setDeleteMemoryOpen} onDelete={handleDelete} itemId={memory.id} isDeleting={false} itemType="memory" />
    </GlassDialog>
  )
}
