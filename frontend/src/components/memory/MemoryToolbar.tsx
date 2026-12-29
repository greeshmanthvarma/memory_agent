import { useState } from "react"
import { Loader2, Search, X } from "lucide-react"
import OptionTabs from "@/components/OptionTabs"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from "@/components/ui/input-group"
import {
  CATEGORY_LABELS, hasActiveFilters, KIND_LABELS, NO_FILTERS, toOptions, TYPE_LABELS,
  type MemoryFilters, type Option,
} from "@/lib/memories"
import { pluralize } from "@/lib/utils"

const COLLAPSED_TAG_COUNT = 10

function withAll<T extends string>(labels: Record<T, string>): Option<T | "all">[] {
  return [{ value: "all", label: "All" }, ...toOptions(labels)]
}

const CATEGORY_OPTIONS = withAll(CATEGORY_LABELS)
const TYPE_OPTIONS = withAll(TYPE_LABELS)
const KIND_OPTIONS = withAll(KIND_LABELS)

interface MemoryToolbarProps {
  filters: MemoryFilters
  onFiltersChange: (filters: MemoryFilters) => void
  tags: string[]
  /** The search currently applied, or null when browsing everything. */
  activeQuery: string | null
  isSearching: boolean
  onSearch: (query: string) => void
  onClearSearch: () => void
  visibleCount: number
}

export default function MemoryToolbar({
  filters, onFiltersChange, tags, activeQuery, isSearching, onSearch, onClearSearch, visibleCount,
}: MemoryToolbarProps) {
  const [query, setQuery] = useState("")
  const [showAllTags, setShowAllTags] = useState(false)

  // Selected tags stay visible even when the list is collapsed.
  const visibleTags = showAllTags
    ? tags
    : tags.filter((tag, i) => i < COLLAPSED_TAG_COUNT || filters.tags.includes(tag))
  const hiddenTagCount = tags.length - visibleTags.length

  function toggleTag(tag: string) {
    onFiltersChange({
      ...filters,
      tags: filters.tags.includes(tag) ? filters.tags.filter((t) => t !== tag) : [...filters.tags, tag],
    })
  }

  function clearSearch() {
    setQuery("")
    onClearSearch()
  }

  return (
    <div className="space-y-3">
      <form
        role="search"
        className="max-w-xl"
        onSubmit={(e) => {
          e.preventDefault()
          if (query.trim()) onSearch(query.trim())
          else clearSearch()
        }}
      >
        <InputGroup className="bg-background/40 backdrop-blur-xl">
          <InputGroupAddon>
            <Search />
          </InputGroupAddon>
          <InputGroupInput
            placeholder="Search by meaning, like “where I live”"
            aria-label="Search memories"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <InputGroupAddon align="inline-end">
            {(query || activeQuery) && (
              <InputGroupButton size="icon-xs" onClick={clearSearch} aria-label="Clear search">
                <X />
              </InputGroupButton>
            )}
            <InputGroupButton type="submit" variant="secondary" disabled={isSearching || !query.trim()}>
              {isSearching && <Loader2 className="animate-spin" />}
              Search
            </InputGroupButton>
          </InputGroupAddon>
        </InputGroup>
      </form>

      <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
        <OptionTabs
          label="Category"
          value={filters.category}
          options={CATEGORY_OPTIONS}
          onChange={(category) => onFiltersChange({ ...filters, category })}
        />
        <OptionTabs
          label="Type"
          value={filters.type}
          options={TYPE_OPTIONS}
          onChange={(type) => onFiltersChange({ ...filters, type })}
        />
        <OptionTabs
          label="Kind"
          value={filters.kind}
          options={KIND_OPTIONS}
          onChange={(kind) => onFiltersChange({ ...filters, kind })}
        />
      </div>

      {tags.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="mr-0.5 text-xs text-muted-foreground">Tags</span>
          {visibleTags.map((tag) => {
            const selected = filters.tags.includes(tag)
            return (
              <Badge key={tag} asChild variant={selected ? "default" : "outline"} className="font-normal">
                <button
                  type="button"
                  aria-pressed={selected}
                  onClick={() => toggleTag(tag)}
                  className={selected ? "cursor-pointer" : "cursor-pointer hover:bg-accent"}
                >
                  {tag}
                </button>
              </Badge>
            )
          })}
          {(hiddenTagCount > 0 || showAllTags) && tags.length > COLLAPSED_TAG_COUNT && (
            <Button
              variant="ghost"
              size="xs"
              className="cursor-pointer text-muted-foreground"
              onClick={() => setShowAllTags(!showAllTags)}
            >
              {showAllTags ? "Show fewer" : `${hiddenTagCount} more`}
            </Button>
          )}
        </div>
      )}

      {(activeQuery || hasActiveFilters(filters)) && (
        <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground" role="status">
          <span>
            {pluralize(visibleCount, activeQuery ? "result" : "memory", activeQuery ? "results" : "memories")}
            {activeQuery && <> for “{activeQuery}”</>}
          </span>
          {activeQuery && (
            <Button variant="ghost" size="xs" className="cursor-pointer" onClick={clearSearch}>Clear search</Button>
          )}
          {hasActiveFilters(filters) && (
            <Button variant="ghost" size="xs" className="cursor-pointer" onClick={() => onFiltersChange(NO_FILTERS)}>
              Clear filters
            </Button>
          )}
        </div>
      )}
    </div>
  )
}
