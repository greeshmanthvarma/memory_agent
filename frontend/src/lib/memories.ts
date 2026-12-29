import type { Memory, MemoryCategory, MemoryKind, MemoryMatch, MemorySource, MemoryType } from "@/types"

export const CATEGORY_LABELS: Record<MemoryCategory, string> = {
  fact: "Fact",
  preference: "Preference",
  event: "Event",
}

export const TYPE_LABELS: Record<MemoryType, string> = {
  explicit: "Explicit",
  implicit: "Implicit",
}

export const KIND_LABELS: Record<MemoryKind, string> = {
  core: "Core",
  semantic: "Semantic",
  episodic: "Episodic",
  procedural: "Procedural",
}

export const SOURCE_LABELS: Record<MemorySource, string> = {
  chat: "Chat",
  manual: "Added by you",
  mcp: "MCP",
  import: "Import",
  calendar: "Calendar",
  photo: "Photo",
}

export interface Option<T extends string> {
  value: T
  label: string
}

export function toOptions<T extends string>(labels: Record<T, string>): Option<T>[] {
  return (Object.entries(labels) as [T, string][]).map(([value, label]) => ({ value, label }))
}

export interface MemoryFilters {
  category: MemoryCategory | "all"
  type: MemoryType | "all"
  kind: MemoryKind | "all"
  tags: string[]
}

export const NO_FILTERS: MemoryFilters = { category: "all", type: "all", kind: "all", tags: [] }

export function hasActiveFilters({ category, type, kind, tags }: MemoryFilters): boolean {
  return category !== "all" || type !== "all" || kind !== "all" || tags.length > 0
}

export function matchesFilters(memory: Memory, { category, type, kind, tags }: MemoryFilters): boolean {
  return (
    (category === "all" || memory.memory_category === category) &&
    (type === "all" || memory.memory_type === type) &&
    (kind === "all" || memory.kind === kind) &&
    tags.every((tag) => memory.tags.includes(tag))
  )
}

/** Distinct tags, most used first. */
export function rankTags(memories: Memory[]): string[] {
  const counts = new Map<string, number>()
  for (const memory of memories) {
    for (const tag of memory.tags) counts.set(tag, (counts.get(tag) ?? 0) + 1)
  }
  return [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([tag]) => tag)
}

export function parseTags(input: string): string[] {
  return [...new Set(input.split(",").map((tag) => tag.trim().replace(/^#/, "")).filter(Boolean))]
}

/** The score results are ranked by; similarity alone is 0 for graph neighbours. */
export function matchScore(match: MemoryMatch): number {
  return match.composite_score ?? match.similarity
}
