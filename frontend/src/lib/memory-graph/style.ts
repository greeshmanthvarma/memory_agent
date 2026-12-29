import type { LucideIcon } from "lucide-react"
import { Building2, Lightbulb, MapPin, User } from "lucide-react"
import type { MemoryKind } from "@/types"

/** Theme token per memory kind; shared by the canvas and the legend. */
export const KIND_COLOR_VARS: Record<MemoryKind, string> = {
  core: "--chart-1",
  semantic: "--chart-2",
  episodic: "--chart-3",
  procedural: "--chart-4",
}

export type EntityGroup = "person" | "location" | "organization" | "concept"

// Entity types are free text from the extraction model, so fold common synonyms together.
const ENTITY_SYNONYMS: Record<string, EntityGroup> = {
  person: "person", people: "person", user: "person", friend: "person", family: "person",
  location: "location", place: "location", city: "location", country: "location", region: "location", neighborhood: "location",
  organization: "organization", organisation: "organization", company: "organization", employer: "organization",
  school: "organization", university: "organization", team: "organization", restaurant: "organization",
}

export function entityGroup(entityType: string): EntityGroup {
  return ENTITY_SYNONYMS[entityType.trim().toLowerCase()] ?? "concept"
}

export const ENTITY_GROUPS: Record<EntityGroup, { label: string; icon: LucideIcon; glyph: string }> = {
  person: {
    label: "Person",
    icon: User,
    glyph: "M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2 M8 7a4 4 0 1 0 8 0a4 4 0 1 0-8 0",
  },
  location: {
    label: "Location",
    icon: MapPin,
    glyph:
      "M20 10c0 4.993-5.539 10.193-7.399 11.799a1 1 0 0 1-1.202 0C9.539 20.193 4 14.993 4 10a8 8 0 0 1 16 0 M9 10a3 3 0 1 0 6 0a3 3 0 1 0-6 0",
  },
  organization: {
    label: "Organization",
    icon: Building2,
    glyph:
      "M10 12h4 M10 8h4 M14 21v-3a2 2 0 0 0-4 0v3 M6 10H4a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-2 M6 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16",
  },
  concept: {
    label: "Concept",
    icon: Lightbulb,
    glyph:
      "M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5 M9 18h6 M10 22h4",
  },
}
