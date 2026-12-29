import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useAuth } from '@/AuthContext'
import { toast } from 'sonner'
import MemoryBubblesGrid from '@/components/memory/MemoryBubblesGrid'
import MemoryGraphView from '@/components/memory/MemoryGraphView'
import MemoryList from '@/components/memory/MemoryList'
import MemoryDialog from '@/components/memory/MemoryDialog'
import MemoryToolbar from '@/components/memory/MemoryToolbar'
import { Button } from '@/components/ui/button'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { ArrowLeftIcon, Bubbles, LayoutGrid, Loader2, Moon, Sparkles, Sun, Waypoints } from 'lucide-react'
import { useTheme } from '@/ThemeContext'
import { useNavigate } from 'react-router-dom'
import { matchesFilters, NO_FILTERS, rankTags, type MemoryFilters } from '@/lib/memories'
import { useMemoryInspector } from '@/hooks/use-memory-inspector'
import { pluralize } from '@/lib/utils'
import type { ConsolidationReport, Memory, MemoryMatch } from '@/types'

type ViewMode = 'bubbles' | 'list' | 'graph'

const VIEW_OPTIONS = [
  { value: 'bubbles', label: 'Bubbles', icon: Bubbles },
  { value: 'list', label: 'List', icon: LayoutGrid },
  { value: 'graph', label: 'Graph', icon: Waypoints },
]

interface SearchState {
  query: string
  matches: MemoryMatch[]
}

export default function MemorySpacePage() {
  const [memories, setMemories] = useState<Memory[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const { user } = useAuth()
  const [view, setView] = useState<ViewMode>('bubbles')
  const [graphRefreshKey, setGraphRefreshKey] = useState(0)
  const { theme, toggleTheme } = useTheme()
  const navigate = useNavigate()
  const inspector = useMemoryInspector()
  const [filters, setFilters] = useState<MemoryFilters>(NO_FILTERS)
  const [search, setSearch] = useState<SearchState | null>(null)
  const [isSearching, setIsSearching] = useState(false)
  const [isConsolidating, setIsConsolidating] = useState(false)
  const latestSearchRef = useRef(0)

  const matchById = useMemo(
    () => search && new Map(search.matches.map((match) => [match.memory.id, match])),
    [search],
  )
  const visibleMemories = useMemo(() => {
    const source = search ? search.matches.map((match) => match.memory) : memories
    return source.filter((memory) => matchesFilters(memory, filters))
  }, [memories, search, filters])
  const tags = useMemo(() => rankTags(memories), [memories])

  useEffect(() => {
    if (!user) {
      setIsLoading(false)
      navigate('/', { replace: true })
    }
  }, [user, navigate])

  const fetchMemories = useCallback(async () => {
    if (!user) { setIsLoading(false); return }
    try {
      const response = await fetch('/api/memory', { credentials: 'include', headers: { 'Content-Type': 'application/json' } })
      if (response.ok) {
        const data: Memory[] = await response.json()
        setMemories(data || [])
      } else {
        const errorData = await response.json().catch(() => ({}))
        toast.error((errorData as { detail?: string }).detail || 'Failed to fetch memories')
      }
    } catch (error) {
      toast.error('Failed to fetch memories: ' + (error instanceof Error ? error.message : 'Unknown error'))
    } finally {
      setIsLoading(false)
    }
  }, [user])

  useEffect(() => {
    fetchMemories()
  }, [fetchMemories])

  async function handleSearch(query: string) {
    const requestId = ++latestSearchRef.current
    setIsSearching(true)
    try {
      const response = await fetch(`/api/memory/related?query=${encodeURIComponent(query)}`, { credentials: 'include' })
      if (!response.ok) throw new Error('Search failed')
      const matches: MemoryMatch[] = await response.json()
      if (latestSearchRef.current === requestId) setSearch({ query, matches })
    } catch {
      if (latestSearchRef.current === requestId) toast.error('Search failed. Please try again.')
    } finally {
      if (latestSearchRef.current === requestId) setIsSearching(false)
    }
  }

  function handleClearSearch() {
    latestSearchRef.current++ // drop any search still in flight
    setIsSearching(false)
    setSearch(null)
  }

  function refreshAfterChange() {
    fetchMemories()
    setGraphRefreshKey((key) => key + 1)
    if (search) handleSearch(search.query)
  }

  function handleGraphMemoryClick(memoryId: string) {
    // The list only holds active memories, so superseded ones are fetched on demand.
    const loaded = memories.find((memory) => memory.id === memoryId)
    if (loaded) inspector.inspect(loaded)
    else inspector.inspectById(memoryId)
  }

  async function handleConsolidate() {
    setIsConsolidating(true)
    try {
      const response = await fetch('/api/memory/consolidate', { method: 'POST', credentials: 'include' })
      if (!response.ok) throw new Error('Consolidation failed')
      const report: ConsolidationReport = await response.json()
      const description = [
        `${pluralize(report.events_scanned, 'event')} scanned`,
        `${pluralize(report.patterns_created, 'pattern')} created`,
        `${pluralize(report.skipped_duplicates, 'duplicate')} skipped`,
      ].join(', ')
      if (report.patterns_created > 0) {
        toast.success('Memories consolidated', { description })
        refreshAfterChange()
      } else {
        toast.info('No new patterns found', { description })
      }
    } catch {
      toast.error('Failed to consolidate memories')
    } finally {
      setIsConsolidating(false)
    }
  }

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="flex flex-wrap justify-between items-center gap-3 mb-4">
        <div className="flex items-center justify-center gap-2">
          <Button onClick={() => navigate(-1)} variant="ghost" size="icon" className="cursor-pointer">
            <ArrowLeftIcon className="w-4 h-4" />
          </Button>
          <h1 className="text-2xl font-bold">Memory Space</h1>
        </div>
        <div className="flex items-center gap-2">
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="outline"
                className="cursor-pointer"
                aria-label="Consolidate"
                onClick={handleConsolidate}
                disabled={isConsolidating || isLoading}
              >
                {isConsolidating ? <Loader2 className="animate-spin" /> : <Sparkles />}
                <span className="hidden sm:inline">{isConsolidating ? 'Consolidating…' : 'Consolidate'}</span>
              </Button>
            </TooltipTrigger>
            <TooltipContent className="max-w-xs">
              <p>Looks for patterns across your recent events (episodic) and saves them as lasting facts or preferences (semantic). The original events are kept.</p>
            </TooltipContent>
          </Tooltip>
          <Tabs value={view} onValueChange={(next) => setView(next as ViewMode)}>
            <TabsList aria-label="View">
              {VIEW_OPTIONS.map(({ value, label, icon: Icon }) => (
                <TabsTrigger key={value} value={value} className="cursor-pointer">
                  <Icon className="hidden sm:block" />
                  {label}
                </TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
          <button
            onClick={toggleTheme}
            className="p-2 rounded-full cursor-pointer bg-white/30 dark:bg-gray-900/50 backdrop-blur-xl border border-white/30 dark:border-white/10 hover:bg-white/40 dark:hover:bg-gray-900/60 transition-all"
            aria-label="Toggle theme"
          >
            {theme === 'dark' ? <Sun className="w-5 h-5 text-black dark:text-white" /> : <Moon className="w-5 h-5 text-black dark:text-white" />}
          </button>
        </div>
      </div>
      {isLoading ? (
        <div className="flex items-center justify-center h-64">
          <div className="flex flex-col items-center gap-2">
            <div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin" />
            <p className="text-sm text-muted-foreground">Loading memories...</p>
          </div>
        </div>
      ) : memories.length === 0 ? (
        <div className="flex items-center justify-center h-64">
          <p className="text-muted-foreground">No memories yet. Log a memory or start chatting to create memories!</p>
        </div>
      ) : view === 'graph' ? (
        <MemoryGraphView onMemoryClick={handleGraphMemoryClick} refreshKey={graphRefreshKey} />
      ) : (
        <>
          <MemoryToolbar
            filters={filters}
            onFiltersChange={setFilters}
            tags={tags}
            activeQuery={search?.query ?? null}
            isSearching={isSearching}
            onSearch={handleSearch}
            onClearSearch={handleClearSearch}
            visibleCount={visibleMemories.length}
          />
          {visibleMemories.length === 0 ? (
            <div className="flex items-center justify-center h-64">
              <p className="text-muted-foreground">
                {search ? 'No memories match this search and filters.' : 'No memories match these filters.'}
              </p>
            </div>
          ) : view === 'bubbles' ? (
            <MemoryBubblesGrid memories={visibleMemories} matches={matchById ?? undefined} onMemoryClick={inspector.inspect} />
          ) : (
            <MemoryList memories={visibleMemories} matches={matchById ?? undefined} onMemoryClick={inspector.inspect} />
          )}
        </>
      )}
      <MemoryDialog open={inspector.open} onOpenChange={inspector.setOpen} memory={inspector.memory} fetchMemories={refreshAfterChange} />
    </div>
  )
}
