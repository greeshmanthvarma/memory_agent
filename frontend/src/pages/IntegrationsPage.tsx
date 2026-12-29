import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react'
import {
  Check,
  Copy,
  Download,
  FileJson,
  FileText,
  KeyRound,
  Loader2,
  Plus,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { useAuth } from '@/AuthContext'
import ThemeToggle from '@/components/ThemeToggle'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Separator } from '@/components/ui/separator'
import { SidebarTrigger } from '@/components/ui/sidebar'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

const CARD_CLASS = 'gap-4 bg-card/60 py-5 backdrop-blur-xl'

interface ApiKeyItem {
  id: string
  name: string
  key_prefix: string
  scopes: string[]
  last_used_at: string | null
  revoked_at: string | null
  created_at: string
}

interface CreatedApiKey extends ApiKeyItem {
  api_key: string
}

interface ImportReport {
  format: string
  conversations_parsed: number
  candidates_extracted: number
  memories_created: number
  duplicates_skipped: number
  errors: string[]
}

type ImportFormat = 'markdown' | 'coherence_json' | 'chatgpt_json'

function formatTimestamp(iso: string | null): string {
  if (!iso) return 'Never'
  return new Date(iso).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export default function IntegrationsPage() {
  const { user } = useAuth()
  const navigate = useNavigate()

  // API keys state
  const [keys, setKeys] = useState<ApiKeyItem[]>([])
  const [loadingKeys, setLoadingKeys] = useState(true)
  const [keyName, setKeyName] = useState('')
  const [scopeRead, setScopeRead] = useState(true)
  const [scopeWrite, setScopeWrite] = useState(true)
  const [creatingKey, setCreatingKey] = useState(false)
  const [newlyCreatedKey, setNewlyCreatedKey] = useState<CreatedApiKey | null>(null)
  const [copiedId, setCopiedId] = useState<string | null>(null)
  const [revokingId, setRevokingId] = useState<string | null>(null)

  // Export state
  const [includeSuperseded, setIncludeSuperseded] = useState(false)
  const [systemPromptPreview, setSystemPromptPreview] = useState<string | null>(null)
  const [loadingPrompt, setLoadingPrompt] = useState(false)
  const [downloadingFmt, setDownloadingFmt] = useState<string | null>(null)

  // Import state
  const [importFormat, setImportFormat] = useState<ImportFormat>('markdown')
  const [importText, setImportText] = useState('')
  const [importing, setImporting] = useState(false)
  const [importReport, setImportReport] = useState<ImportReport | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const mcpEndpoint =
    typeof window !== 'undefined' ? `${window.location.origin}/api/mcp` : 'https://coherence-agent.vercel.app/api/mcp'

  const mcpConfigSnippet = JSON.stringify(
    {
      mcpServers: {
        coherence: {
          url: mcpEndpoint,
          headers: {
            Authorization: `Bearer ${newlyCreatedKey?.api_key ?? 'coh_your_api_key_here'}`,
          },
        },
      },
    },
    null,
    2
  )

  const fetchKeys = useCallback(async () => {
    setLoadingKeys(true)
    try {
      const res = await fetch('/api/keys', { credentials: 'include' })
      if (!res.ok) throw new Error('Failed to load API keys')
      setKeys(await res.json())
    } catch {
      toast.error('Failed to load API keys')
    } finally {
      setLoadingKeys(false)
    }
  }, [])

  useEffect(() => {
    if (!user) {
      navigate('/', { replace: true })
      return
    }
    fetchKeys()
  }, [user, navigate, fetchKeys])

  async function copyText(text: string, id: string, label: string) {
    try {
      await navigator.clipboard.writeText(text)
      setCopiedId(id)
      toast.success(`${label} copied to clipboard`)
      setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 2000)
    } catch {
      toast.error('Could not copy to clipboard')
    }
  }

  async function handleCreateKey() {
    if (!keyName.trim()) {
      toast.error('Enter a name for this API key')
      return
    }
    const scopes: string[] = []
    if (scopeRead) scopes.push('memory:read')
    if (scopeWrite) scopes.push('memory:write')
    if (scopes.length === 0) {
      toast.error('Select at least one scope')
      return
    }

    setCreatingKey(true)
    try {
      const res = await fetch('/api/keys', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: keyName.trim(), scopes }),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error((err as { detail?: string }).detail || 'Failed to create API key')
      }
      const created: CreatedApiKey = await res.json()
      setNewlyCreatedKey(created)
      setKeyName('')
      toast.success('API key created—copy it now, it will only be shown once.')
      fetchKeys()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to create API key')
    } finally {
      setCreatingKey(false)
    }
  }

  async function handleRevokeKey(id: string) {
    setRevokingId(id)
    try {
      const res = await fetch(`/api/keys/${id}`, { method: 'DELETE', credentials: 'include' })
      if (!res.ok) throw new Error('Failed to revoke API key')
      toast.success('API key revoked')
      if (newlyCreatedKey?.id === id) setNewlyCreatedKey(null)
      fetchKeys()
    } catch {
      toast.error('Failed to revoke API key')
    } finally {
      setRevokingId(null)
    }
  }

  async function handleDownloadExport(fmt: 'json' | 'markdown') {
    setDownloadingFmt(fmt)
    try {
      const params = new URLSearchParams({
        format: fmt,
        include_superseded: String(includeSuperseded),
        download: 'true',
      })
      const res = await fetch(`/api/memory/export?${params.toString()}`, { credentials: 'include' })
      if (!res.ok) throw new Error('Export failed')
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = fmt === 'json' ? 'coherence-memories.json' : 'coherence-memories.md'
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
      toast.success(`Downloaded ${fmt.toUpperCase()} export`)
    } catch {
      toast.error('Failed to export memories')
    } finally {
      setDownloadingFmt(null)
    }
  }

  async function handleLoadSystemPrompt() {
    setLoadingPrompt(true)
    try {
      const res = await fetch('/api/memory/export?format=system_prompt', { credentials: 'include' })
      if (!res.ok) throw new Error('Failed to build system prompt')
      setSystemPromptPreview(await res.text())
    } catch {
      toast.error('Failed to generate system prompt')
    } finally {
      setLoadingPrompt(false)
    }
  }

  function handleFileSelected(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    if (!file) return
    const reader = new FileReader()
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        setImportText(reader.result)
        toast.success(`Loaded ${file.name}`)
      }
    }
    reader.onerror = () => toast.error('Failed to read file')
    reader.readAsText(file)
    e.target.value = ''
  }

  async function handleImport() {
    if (!importText.trim()) {
      toast.error('Paste content or select a file to import')
      return
    }
    setImporting(true)
    setImportReport(null)
    try {
      let data: unknown = importText
      if (importFormat === 'coherence_json' || importFormat === 'chatgpt_json') {
        try {
          data = JSON.parse(importText)
        } catch {
          throw new Error('Invalid JSON—check the file or pasted text')
        }
      }
      const res = await fetch('/api/memory/import', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ format: importFormat, data }),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error((err as { detail?: string }).detail || 'Import failed')
      }
      const report: ImportReport = await res.json()
      setImportReport(report)
      toast.success(
        `Imported ${report.memories_created} new ${report.memories_created === 1 ? 'memory' : 'memories'} (${report.duplicates_skipped} duplicates skipped)`
      )
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Import failed')
    } finally {
      setImporting(false)
    }
  }

  return (
    <div className="flex h-full flex-col">
      <div className="sticky top-0 z-10 flex items-center justify-between gap-2 border-b border-border/40 px-4 py-2">
        <div className="flex items-center gap-2">
          <div className="shrink-0 md:hidden">
            <SidebarTrigger />
          </div>
          <h1 className="text-lg font-semibold">Integrations & Portability</h1>
        </div>
        <ThemeToggle />
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-6 md:px-6">
        <div className="mx-auto max-w-5xl space-y-6 pb-8">
          <Tabs defaultValue="mcp" className="space-y-6">
            <TabsList>
              <TabsTrigger value="mcp" className="cursor-pointer">Remote MCP & Keys</TabsTrigger>
              <TabsTrigger value="export" className="cursor-pointer">Export</TabsTrigger>
              <TabsTrigger value="import" className="cursor-pointer">Import</TabsTrigger>
            </TabsList>

            {/* Remote MCP & API Keys */}
            <TabsContent value="mcp" className="space-y-6">
              <div className="grid gap-4 lg:grid-cols-5">
                <Card className={cn(CARD_CLASS, 'lg:col-span-3')}>
                  <CardHeader>
                    <CardTitle className="flex items-center gap-2">
                      <KeyRound className="size-4 text-muted-foreground" />
                      Create scoped API key
                    </CardTitle>
                    <CardDescription>
                      Connect Cursor, Claude, Grok Bot, or any Streamable HTTP MCP client to your personal memory store.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-4">
                    <div className="space-y-2">
                      <Label htmlFor="api-key-name">Key label</Label>
                      <Input
                        id="api-key-name"
                        placeholder="e.g. Cursor IDE, Claude Desktop, Grok Bot"
                        value={keyName}
                        onChange={(e) => setKeyName(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') handleCreateKey()
                        }}
                      />
                    </div>
                    <div className="flex flex-wrap gap-6">
                      <div className="flex items-center gap-2">
                        <Switch id="scope-read" checked={scopeRead} onCheckedChange={setScopeRead} />
                        <Label htmlFor="scope-read" className="text-sm font-normal">
                          <code className="text-xs">memory:read</code>
                        </Label>
                      </div>
                      <div className="flex items-center gap-2">
                        <Switch id="scope-write" checked={scopeWrite} onCheckedChange={setScopeWrite} />
                        <Label htmlFor="scope-write" className="text-sm font-normal">
                          <code className="text-xs">memory:write</code>
                        </Label>
                      </div>
                    </div>
                    <Button onClick={handleCreateKey} disabled={creatingKey} className="cursor-pointer">
                      {creatingKey ? <Loader2 className="mr-2 size-4 animate-spin" /> : <Plus className="mr-2 size-4" />}
                      Generate API Key
                    </Button>

                    {newlyCreatedKey && (
                      <div className="rounded-lg border border-border bg-muted/40 p-3 space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-medium">
                            New key created ({newlyCreatedKey.name}) — shown once
                          </span>
                          <Button
                            size="sm"
                            variant="outline"
                            className="h-7 cursor-pointer text-xs"
                            onClick={() => copyText(newlyCreatedKey.api_key, 'new-key', 'API key')}
                          >
                            {copiedId === 'new-key' ? <Check className="mr-1 size-3.5" /> : <Copy className="mr-1 size-3.5" />}
                            Copy key
                          </Button>
                        </div>
                        <code className="block break-all rounded bg-background/80 px-2.5 py-1.5 text-xs">
                          {newlyCreatedKey.api_key}
                        </code>
                      </div>
                    )}
                  </CardContent>
                </Card>

                <Card className={cn(CARD_CLASS, 'lg:col-span-2')}>
                  <CardHeader>
                    <div className="flex items-center justify-between gap-2">
                      <CardTitle>MCP client config</CardTitle>
                      <Button
                        size="sm"
                        variant="outline"
                        className="h-7 cursor-pointer text-xs"
                        onClick={() => copyText(mcpConfigSnippet, 'mcp-snippet', 'MCP config')}
                      >
                        {copiedId === 'mcp-snippet' ? <Check className="mr-1 size-3.5" /> : <Copy className="mr-1 size-3.5" />}
                        Copy JSON
                      </Button>
                    </div>
                    <CardDescription>
                      Streamable HTTP JSON-RPC 2.0 · 6 tools &amp; 2 resources (<code className="text-xs">memory://profile</code>, <code className="text-xs">memory://recent</code>).
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    <pre className="overflow-x-auto rounded-lg border border-border bg-muted/40 p-3 text-xs leading-relaxed">
                      <code>{mcpConfigSnippet}</code>
                    </pre>
                  </CardContent>
                </Card>
              </div>

              <Card className={cn(CARD_CLASS, 'gap-0 overflow-hidden pb-0')}>
                <CardHeader className="px-5 pb-4">
                  <CardTitle>Your API keys</CardTitle>
                  <CardDescription>
                    Only a 12-character prefix and SHA-256 digest are stored. Revoked keys fail immediately.
                  </CardDescription>
                </CardHeader>
                {loadingKeys ? (
                  <div className="space-y-3 px-5 pb-5">
                    <Skeleton className="h-12 rounded-lg" />
                    <Skeleton className="h-12 rounded-lg" />
                  </div>
                ) : keys.length === 0 ? (
                  <div className="px-5 pb-6 text-sm text-muted-foreground">
                    No API keys yet. Generate one above to connect an external AI agent.
                  </div>
                ) : (
                  keys.map((key) => {
                    const isRevoked = Boolean(key.revoked_at)
                    return (
                      <div key={key.id}>
                        <Separator />
                        <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5">
                          <div className="space-y-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className={cn('text-sm font-medium', isRevoked && 'line-through text-muted-foreground')}>
                                {key.name}
                              </span>
                              <code className="rounded bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
                                {key.key_prefix}…
                              </code>
                              {isRevoked && <Badge variant="destructive" className="text-[10px]">Revoked</Badge>}
                              {!isRevoked &&
                                key.scopes.map((scope) => (
                                  <Badge key={scope} variant="outline" className="text-[10px] font-normal">
                                    {scope}
                                  </Badge>
                                ))}
                            </div>
                            <p className="text-xs text-muted-foreground">
                              Created {formatTimestamp(key.created_at)} · Last used {formatTimestamp(key.last_used_at)}
                            </p>
                          </div>
                          {!isRevoked && (
                            <Button
                              variant="outline"
                              size="sm"
                              className="h-8 cursor-pointer text-xs text-destructive hover:text-destructive"
                              disabled={revokingId === key.id}
                              onClick={() => handleRevokeKey(key.id)}
                            >
                              {revokingId === key.id ? (
                                <Loader2 className="mr-1.5 size-3.5 animate-spin" />
                              ) : (
                                <Trash2 className="mr-1.5 size-3.5" />
                              )}
                              Revoke
                            </Button>
                          )}
                        </div>
                      </div>
                    )
                  })
                )}
              </Card>
            </TabsContent>

            {/* Export */}
            <TabsContent value="export" className="space-y-6">
              <Card className={CARD_CLASS}>
                <CardHeader>
                  <CardTitle>Export your memories</CardTitle>
                  <CardDescription>
                    Download a portable backup of your memories and knowledge graph, or copy them as a ready-to-paste system prompt.
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-5">
                  <div className="flex items-center gap-2">
                    <Switch
                      id="include-superseded"
                      checked={includeSuperseded}
                      onCheckedChange={setIncludeSuperseded}
                    />
                    <Label htmlFor="include-superseded" className="text-sm font-normal">
                      Include superseded historical versions
                    </Label>
                  </div>
                  <div className="flex flex-wrap gap-3">
                    <Button
                      variant="outline"
                      className="cursor-pointer"
                      disabled={downloadingFmt === 'json'}
                      onClick={() => handleDownloadExport('json')}
                    >
                      {downloadingFmt === 'json' ? (
                        <Loader2 className="mr-2 size-4 animate-spin" />
                      ) : (
                        <FileJson className="mr-2 size-4" />
                      )}
                      Download JSON Backup
                    </Button>
                    <Button
                      variant="outline"
                      className="cursor-pointer"
                      disabled={downloadingFmt === 'markdown'}
                      onClick={() => handleDownloadExport('markdown')}
                    >
                      {downloadingFmt === 'markdown' ? (
                        <Loader2 className="mr-2 size-4 animate-spin" />
                      ) : (
                        <FileText className="mr-2 size-4" />
                      )}
                      Download Markdown
                    </Button>
                    <Button
                      className="cursor-pointer"
                      disabled={loadingPrompt}
                      onClick={handleLoadSystemPrompt}
                    >
                      {loadingPrompt ? (
                        <Loader2 className="mr-2 size-4 animate-spin" />
                      ) : (
                        <Sparkles className="mr-2 size-4" />
                      )}
                      Generate System Prompt
                    </Button>
                  </div>

                  {systemPromptPreview && (
                    <div className="space-y-2 pt-2">
                      <div className="flex items-center justify-between">
                        <Label className="text-xs text-muted-foreground">System prompt preview</Label>
                        <Button
                          size="sm"
                          variant="outline"
                          className="h-7 cursor-pointer text-xs"
                          onClick={() => copyText(systemPromptPreview, 'sys-prompt', 'System prompt')}
                        >
                          {copiedId === 'sys-prompt' ? (
                            <Check className="mr-1 size-3.5" />
                          ) : (
                            <Copy className="mr-1 size-3.5" />
                          )}
                          Copy Prompt
                        </Button>
                      </div>
                      <Textarea
                        readOnly
                        value={systemPromptPreview}
                        className="min-h-[220px] font-mono text-xs leading-relaxed"
                      />
                    </div>
                  )}
                </CardContent>
              </Card>
            </TabsContent>

            {/* Import */}
            <TabsContent value="import" className="space-y-6">
              <Card className={CARD_CLASS}>
                <CardHeader>
                  <CardTitle>Import memories</CardTitle>
                  <CardDescription>
                    Ingest Markdown notes, a Coherence JSON backup, or an OpenAI ChatGPT <code className="text-xs">conversations.json</code> export. Duplicates are skipped automatically.
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex flex-wrap gap-2">
                      {(
                        [
                          { id: 'markdown', label: 'Markdown Notes' },
                          { id: 'coherence_json', label: 'Coherence JSON' },
                          { id: 'chatgpt_json', label: 'ChatGPT conversations.json' },
                        ] as const
                      ).map((opt) => (
                        <Button
                          key={opt.id}
                          size="sm"
                          variant={importFormat === opt.id ? 'default' : 'outline'}
                          className="cursor-pointer text-xs"
                          onClick={() => setImportFormat(opt.id)}
                        >
                          {opt.label}
                        </Button>
                      ))}
                    </div>
                    <div>
                      <input
                        ref={fileInputRef}
                        type="file"
                        accept=".md,.txt,.json"
                        className="hidden"
                        onChange={handleFileSelected}
                      />
                      <Button
                        size="sm"
                        variant="outline"
                        className="cursor-pointer text-xs"
                        onClick={() => fileInputRef.current?.click()}
                      >
                        <Upload className="mr-1.5 size-3.5" />
                        Load File
                      </Button>
                    </div>
                  </div>

                  <Textarea
                    value={importText}
                    onChange={(e) => setImportText(e.target.value)}
                    placeholder={
                      importFormat === 'markdown'
                        ? '# Core Profile\n- Lives in San Francisco\n## Preferences\n- Prefers concise bullet points'
                        : importFormat === 'coherence_json'
                          ? '{"version": "2.0", "memories": [...]}'
                          : 'Paste ChatGPT conversations.json array or click "Load File"…'
                    }
                    className="min-h-[200px] font-mono text-xs"
                  />

                  <div className="flex items-center gap-3">
                    <Button onClick={handleImport} disabled={importing || !importText.trim()} className="cursor-pointer">
                      {importing ? (
                        <>
                          <Loader2 className="mr-2 size-4 animate-spin" />
                          Importing…
                        </>
                      ) : (
                        <>
                          <Download className="mr-2 size-4 rotate-180" />
                          Import Memories
                        </>
                      )}
                    </Button>
                    {importText && (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="cursor-pointer text-xs"
                        onClick={() => {
                          setImportText('')
                          setImportReport(null)
                        }}
                      >
                        Clear
                      </Button>
                    )}
                  </div>

                  {importReport && (
                    <div className="rounded-lg border border-border bg-muted/40 p-4 space-y-2 text-sm">
                      <p className="font-medium">Import complete</p>
                      <div className="flex flex-wrap gap-2">
                        {importReport.conversations_parsed > 0 && (
                          <Badge variant="outline">
                            {importReport.conversations_parsed} conversations parsed
                          </Badge>
                        )}
                        <Badge variant="outline">{importReport.candidates_extracted} candidates</Badge>
                        <Badge>{importReport.memories_created} created</Badge>
                        <Badge variant="secondary">{importReport.duplicates_skipped} duplicates skipped</Badge>
                      </div>
                      {importReport.errors.length > 0 && (
                        <ul className="list-disc list-inside text-xs text-destructive space-y-0.5 pt-1">
                          {importReport.errors.map((err, i) => (
                            <li key={i}>{err}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                </CardContent>
              </Card>
            </TabsContent>
          </Tabs>
        </div>
      </div>
    </div>
  )
}
