export type MemoryType = "implicit" | "explicit"
export type MemoryKind = "semantic" | "episodic" | "procedural" | "core"
export type MemoryCategory = "fact" | "preference" | "event"
export type MemorySource = "chat" | "manual" | "mcp" | "import" | "calendar" | "photo"
export type MutationAction = "create" | "update" | "merge" | "none"

export interface Memory {
  id: string
  content: string
  summary_long: string | null
  memory_type: MemoryType
  kind: MemoryKind
  memory_category: MemoryCategory | null
  source: MemorySource
  conversation_id: string | null
  user_id: string
  importance_score: number
  confidence: number
  access_count: number
  tags: string[]
  valid_from: string
  valid_to: string | null
  superseded_by_id: string | null
  superseded_at: string | null
  last_accessed_at: string | null
  created_at: string
  updated_at: string
}

export interface Conversation {
  id: string
  title: string | null
}

export interface Message {
  id: string
  content: string
  role: "user" | "assistant"
  conversation_id?: string | null
  created_at?: string
  updated_at?: string
}

export interface User {
  id: string
  username: string
  email: string
  profile_picture: string | null
}

export interface MutationQueueItem {
  id: string
  created_at: string | null
  finished_at?: string | null
  status: "done" | "failed" | "pending" | "processing" | "discarded"
  before_memory_ids?: string[]
  after_memory_ids?: string[]
  retry_count?: number
  payload: {
    action: MutationAction
    reasoning?: string
    memory_content: string | null
    target_memory_ids: string[]
    conversation_id?: string | null
    tags?: string[]
    memory_category?: MemoryCategory | null
  }
}

export interface ApiError {
  detail: string | Array<{ msg: string }>
}

export interface CreateMemoryResponse {
  memory: Memory
  is_duplicate: boolean
  duplicate_type: "exact" | "semantic" | null
}
