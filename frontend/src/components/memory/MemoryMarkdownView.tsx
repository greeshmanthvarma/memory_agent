import { useCallback, useEffect, useState } from 'react'
import {
  AlertTriangle,
  Download,
  FileText,
  FolderOpen,
  Loader2,
  Lock,
  Pencil,
  Plus,
  RefreshCw,
  Save,
} from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Separator } from '@/components/ui/separator'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { cn, pluralize } from '@/lib/utils'

interface MemoryFileMeta {
  path: string
  title: string
  category: 'index' | 'core' | 'procedural' | 'episodic' | 'topic'
  editable: boolean
  memory_count: number
  token_count: number
  hash: string
}

interface MemoryFileDoc {
  path: string
  title: string
  editable: boolean
  content: string
  hash: string
  memory_count: number
  token_count: number
}

interface SaveResponse {
  file: MemoryFileDoc
  diff: {
    created: number
    updated: number
    archived: number
    unchanged: number
  }
}

interface MemoryMarkdownViewProps {
  refreshKey?: number
  onSynced?: () => void
}

export default function MemoryMarkdownView({ refreshKey = 0, onSynced }: MemoryMarkdownViewProps) {
  const [files, setFiles] = useState<MemoryFileMeta[]>([])
  const [selectedPath, setSelectedPath] = useState<string>('MEMORY.md')
  const [doc, setDoc] = useState<MemoryFileDoc | null>(null)
  const [draft, setDraft] = useState<string>('')
  const [paneMode, setPaneMode] = useState<'preview' | 'edit'>('preview')
  const [loadingList, setLoadingList] = useState(true)
  const [loadingDoc, setLoadingDoc] = useState(false)
  const [saving, setSaving] = useState(false)
  const [conflictDoc, setConflictDoc] = useState<MemoryFileDoc | null>(null)
  const [creatingTopic, setCreatingTopic] = useState(false)
  const [newTopicName, setNewTopicName] = useState('')

  const isDirty = Boolean(doc && doc.editable && draft !== doc.content)

  const fetchFileList = useCallback(async () => {
    setLoadingList(true)
    try {
      const res = await fetch('/api/memory/files', { credentials: 'include' })
      if (!res.ok) throw new Error('Failed to load memory files')
      const data: { files: MemoryFileMeta[] } = await res.json()
      setFiles(data.files || [])
    } catch {
      toast.error('Failed to load Markdown memory files')
    } finally {
      setLoadingList(false)
    }
  }, [])

  const fetchFileDoc = useCallback(async (path: string) => {
    setLoadingDoc(true)
    setConflictDoc(null)
    try {
      const res = await fetch(`/api/memory/files/${encodeURI(path)}`, { credentials: 'include' })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error((err as { detail?: string }).detail || 'Failed to load file')
      }
      const loaded: MemoryFileDoc = await res.json()
      setDoc(loaded)
      setDraft(loaded.content)
      if (!loaded.editable) setPaneMode('preview')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to load file')
    } finally {
      setLoadingDoc(false)
    }
  }, [])

  useEffect(() => {
    fetchFileList()
  }, [fetchFileList, refreshKey])

  useEffect(() => {
    fetchFileDoc(selectedPath)
  }, [selectedPath, fetchFileDoc, refreshKey])

  async function handleSave() {
    if (!doc || !doc.editable) return
    setSaving(true)
    setConflictDoc(null)
    try {
      const res = await fetch(`/api/memory/files/${encodeURI(doc.path)}`, {
        method: 'PUT',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content: draft, expected_hash: doc.hash }),
      })
      if (res.status === 409) {
        const conflictBody = await res.json().catch(() => ({}))
        const fresh = (conflictBody as { current_file?: MemoryFileDoc }).current_file ?? null
        setConflictDoc(fresh)
        toast.error('File changed in the background—reload to merge your edits.')
        return
      }
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error((err as { detail?: string }).detail || 'Failed to sync Markdown file')
      }
      const result: SaveResponse = await res.json()
      setDoc(result.file)
      setDraft(result.file.content)
      const parts = [
        result.diff.created ? `${result.diff.created} added` : null,
        result.diff.updated ? `${result.diff.updated} updated` : null,
        result.diff.archived ? `${result.diff.archived} archived` : null,
      ].filter(Boolean)
      toast.success('Synced to Postgres', {
        description: parts.length > 0 ? parts.join(', ') : 'No memory changes detected',
      })
      fetchFileList()
      onSynced?.()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to sync file')
    } finally {
      setSaving(false)
    }
  }

  function handleDownload() {
    if (!doc) return
    const blob = new Blob([draft], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = doc.title
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  }

  function handleOpenNewTopic() {
    const slug = newTopicName
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
    if (!slug) {
      toast.error('Enter a topic name (e.g. projects, books, travel)')
      return
    }
    const path = `topics/${slug}.md`
    setSelectedPath(path)
    setPaneMode('edit')
    setNewTopicName('')
    setCreatingTopic(false)
  }

  const rootFiles = files.filter((f) => f.category !== 'topic')
  const topicFiles = files.filter((f) => f.category === 'topic')

  return (
    <div className="mt-4 grid gap-4 lg:grid-cols-[260px_1fr] min-h-[620px]">
      {/* File tree sidebar */}
      <Card className="flex flex-col gap-3 bg-card/60 p-3 backdrop-blur-xl">
        <div className="flex items-center justify-between px-1">
          <span className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
            Memory Vault
          </span>
          <Button
            variant="ghost"
            size="sm"
            className="h-7 cursor-pointer px-2 text-xs"
            onClick={() => setCreatingTopic((v) => !v)}
          >
            <Plus className="mr-1 size-3.5" />
            Topic
          </Button>
        </div>

        {creatingTopic && (
          <div className="flex gap-1.5 px-1">
            <Input
              value={newTopicName}
              onChange={(e) => setNewTopicName(e.target.value)}
              placeholder="e.g. projects"
              className="h-8 text-xs"
              onKeyDown={(e) => {
                if (e.key === 'Enter') handleOpenNewTopic()
                if (e.key === 'Escape') setCreatingTopic(false)
              }}
              autoFocus
            />
            <Button size="sm" className="h-8 cursor-pointer px-2.5 text-xs" onClick={handleOpenNewTopic}>
              Open
            </Button>
          </div>
        )}

        {loadingList && files.length === 0 ? (
          <div className="space-y-2 p-1">
            <Skeleton className="h-8 rounded-md" />
            <Skeleton className="h-8 rounded-md" />
            <Skeleton className="h-8 rounded-md" />
          </div>
        ) : (
          <div className="space-y-1">
            {rootFiles.map((file) => {
              const active = selectedPath === file.path
              return (
                <button
                  key={file.path}
                  type="button"
                  onClick={() => setSelectedPath(file.path)}
                  className={cn(
                    'flex w-full cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition-colors',
                    active
                      ? 'bg-accent text-accent-foreground font-medium'
                      : 'text-muted-foreground hover:bg-accent/50 hover:text-foreground',
                  )}
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <FileText className="size-3.5 shrink-0" />
                    <span className="truncate font-mono">{file.title}</span>
                  </span>
                  <span className="flex shrink-0 items-center gap-1.5">
                    {!file.editable && <Lock className="size-3 opacity-60" />}
                    <Badge variant="outline" className="h-4 px-1.5 text-[10px] font-normal tabular-nums">
                      {file.memory_count}
                    </Badge>
                  </span>
                </button>
              )
            })}

            <Separator className="my-2" />

            <div className="flex items-center gap-1.5 px-2 py-1 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
              <FolderOpen className="size-3.5" />
              topics/
            </div>

            {topicFiles.length === 0 ? (
              <p className="px-2.5 py-1 text-xs text-muted-foreground">No topic files yet.</p>
            ) : (
              topicFiles.map((file) => {
                const active = selectedPath === file.path
                return (
                  <button
                    key={file.path}
                    type="button"
                    onClick={() => setSelectedPath(file.path)}
                    className={cn(
                      'flex w-full cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 pl-5 text-left text-xs transition-colors',
                      active
                        ? 'bg-accent text-accent-foreground font-medium'
                        : 'text-muted-foreground hover:bg-accent/50 hover:text-foreground',
                    )}
                  >
                    <span className="truncate font-mono">{file.title}</span>
                    <Badge variant="outline" className="h-4 px-1.5 text-[10px] font-normal tabular-nums">
                      {file.memory_count}
                    </Badge>
                  </button>
                )
              })
            )}
          </div>
        )}
      </Card>

      {/* Main Preview / Editor pane */}
      <Card className="flex flex-col gap-0 overflow-hidden bg-card/60 py-0 backdrop-blur-xl">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/60 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <code className="text-sm font-semibold">{selectedPath}</code>
            {doc && (
              <>
                <Badge variant={doc.editable ? 'secondary' : 'outline'} className="text-[10px] font-normal">
                  {doc.editable ? 'Editable · Syncs to Postgres' : 'Read-only compiled view'}
                </Badge>
                <span className="text-xs text-muted-foreground tabular-nums">
                  {pluralize(doc.memory_count, 'memory', 'memories')} · ~{doc.token_count} tokens
                </span>
              </>
            )}
          </div>

          <div className="flex items-center gap-2">
            {doc?.editable && (
              <Tabs value={paneMode} onValueChange={(v) => setPaneMode(v as 'preview' | 'edit')}>
                <TabsList className="h-8">
                  <TabsTrigger value="preview" className="h-6 cursor-pointer px-2.5 text-xs">
                    Preview
                  </TabsTrigger>
                  <TabsTrigger value="edit" className="h-6 cursor-pointer px-2.5 text-xs">
                    <Pencil className="mr-1 size-3" />
                    Edit
                  </TabsTrigger>
                </TabsList>
              </Tabs>
            )}

            <Button
              variant="outline"
              size="sm"
              className="h-8 cursor-pointer text-xs"
              onClick={handleDownload}
              disabled={!doc}
            >
              <Download className="mr-1.5 size-3.5" />
              .md
            </Button>

            {doc?.editable && (
              <Button
                size="sm"
                className="h-8 cursor-pointer text-xs"
                onClick={handleSave}
                disabled={saving || !isDirty}
              >
                {saving ? (
                  <>
                    <Loader2 className="mr-1.5 size-3.5 animate-spin" />
                    Syncing…
                  </>
                ) : (
                  <>
                    <Save className="mr-1.5 size-3.5" />
                    Save &amp; Sync
                  </>
                )}
              </Button>
            )}
          </div>
        </div>

        {conflictDoc && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs">
            <span className="flex items-center gap-2">
              <AlertTriangle className="size-4 text-amber-500" />
              This file was updated in the background while you were editing.
            </span>
            <Button
              size="sm"
              variant="outline"
              className="h-7 cursor-pointer text-xs"
              onClick={() => {
                setDoc(conflictDoc)
                setDraft(conflictDoc.content)
                setConflictDoc(null)
              }}
            >
              <RefreshCw className="mr-1.5 size-3" />
              Reload latest
            </Button>
          </div>
        )}

        <div className="flex-1 p-5 overflow-y-auto">
          {loadingDoc && !doc ? (
            <div className="space-y-3">
              <Skeleton className="h-7 w-48" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-5/6" />
              <Skeleton className="h-4 w-4/6" />
            </div>
          ) : paneMode === 'edit' && doc?.editable ? (
            <div className="flex h-full flex-col gap-2">
              <Textarea
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                className="min-h-[480px] flex-1 resize-none font-mono text-xs leading-relaxed"
                placeholder="- Add one memory per bullet line..."
              />
              <p className="text-[11px] text-muted-foreground">
                One memory per bullet line (<code>- ...</code>). Edited bullets create versioned updates (preserving history); removed bullets are soft-archived (<code>valid_to = now</code>).
              </p>
            </div>
          ) : (
            <div className="prose-sm max-w-none break-words text-sm leading-relaxed [&_h1]:mb-3 [&_h1]:text-xl [&_h1]:font-bold [&_h2]:mt-5 [&_h2]:mb-2 [&_h2]:text-sm [&_h2]:font-semibold [&_h2]:uppercase [&_h2]:tracking-wider [&_h2]:text-muted-foreground [&_blockquote]:mb-4 [&_blockquote]:border-l-2 [&_blockquote]:border-border [&_blockquote]:pl-3 [&_blockquote]:text-xs [&_blockquote]:text-muted-foreground [&_ul]:list-disc [&_ul]:space-y-1.5 [&_ul]:pl-5 [&_code]:rounded [&_code]:bg-muted [&_code]:px-1.5 [&_code]:py-0.5 [&_code]:text-xs [&_hr]:my-5 [&_hr]:border-border">
              <ReactMarkdown>{draft || ''}</ReactMarkdown>
            </div>
          )}
        </div>
      </Card>
    </div>
  )
}
