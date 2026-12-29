from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional
import uuid

from pydantic import BaseModel, Field

from app.state_models import ReflectionOutput

MemoryTypeLiteral = Literal["explicit", "implicit"]
MemoryKindLiteral = Literal["semantic", "episodic", "procedural", "core"]
MemoryCategoryLiteral = Literal["fact", "preference", "event"]
MemorySourceLiteral = Literal["chat", "manual", "mcp", "import", "calendar", "photo"]


class Memory(BaseModel):
    id: uuid.UUID
    content: str
    summary_long: Optional[str] = None
    memory_type: MemoryTypeLiteral
    kind: MemoryKindLiteral = "semantic"
    memory_category: Optional[MemoryCategoryLiteral] = None
    source: MemorySourceLiteral = "chat"
    conversation_id: Optional[uuid.UUID] = None
    user_id: uuid.UUID
    importance_score: float = 5.0
    confidence: float = 1.0
    access_count: int = 0
    tags: List[str] = Field(default_factory=list)
    valid_from: datetime
    valid_to: Optional[datetime] = None
    superseded_by_id: Optional[uuid.UUID] = None
    superseded_at: Optional[datetime] = None
    last_accessed_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class MemoryCreate(BaseModel):
    content: str
    summary_long: Optional[str] = None
    memory_type: MemoryTypeLiteral = "explicit"
    kind: Optional[MemoryKindLiteral] = None
    memory_category: Optional[MemoryCategoryLiteral] = None
    source: Optional[MemorySourceLiteral] = None
    conversation_id: Optional[uuid.UUID] = None
    importance_score: float = 5.0
    confidence: float = 1.0
    tags: List[str] = Field(default_factory=list)
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None


class MemoryUpdate(BaseModel):
    content: Optional[str] = None
    summary_long: Optional[str] = None
    kind: Optional[MemoryKindLiteral] = None
    memory_category: Optional[MemoryCategoryLiteral] = None
    source: Optional[MemorySourceLiteral] = None
    conversation_id: Optional[uuid.UUID] = None
    importance_score: Optional[float] = None
    confidence: Optional[float] = None
    tags: Optional[List[str]] = None
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None
    superseded_by_id: Optional[uuid.UUID] = None
    superseded_at: Optional[datetime] = None


class Message(BaseModel):
    id: uuid.UUID
    content: str
    role: Literal["user", "assistant"]
    conversation_id: Optional[uuid.UUID] = None
    created_at: datetime
    updated_at: datetime


class MessageCreate(BaseModel):
    content: str
    role: Literal["user", "assistant"]
    conversation_id: Optional[uuid.UUID] = None


class ConversationRead(BaseModel):
    id: uuid.UUID
    title: Optional[str] = None
    messages: List[Message] = Field(default_factory=list)
    user_id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class ConversationCreate(BaseModel):
    id: uuid.UUID
    title: Optional[str] = None
    messages: List[Message] = Field(default_factory=list)
    user_id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class UserRegister(BaseModel):
    email: str
    username: str
    password: str


class UserLogin(BaseModel):
    identifier: str
    password: str


class ChatRequest(BaseModel):
    user_message: str
    conversation_id: uuid.UUID
    mode: Literal["pipeline", "agentic"] = "pipeline"


class AgentRunStepRead(BaseModel):
    id: uuid.UUID
    step_name: str
    step_order: int
    started_at: datetime
    duration_ms: float
    metadata: dict = Field(default_factory=dict)


class AgentRunRead(BaseModel):
    id: uuid.UUID
    conversation_id: Optional[uuid.UUID] = None
    mode: str
    intent: Optional[str] = None
    retrieval_query: Optional[str] = None
    retry_count: int = 0
    retrieved_memories: List[dict] = Field(default_factory=list)
    total_ms: Optional[float] = None
    ttft_ms: Optional[float] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    cost_usd: Optional[float] = None
    created_at: datetime
    steps: List[AgentRunStepRead] = Field(default_factory=list)


class RunMetrics(BaseModel):
    """Aggregates over a set of agent runs. Latencies are null when no run recorded one."""

    total_runs: int = 0
    avg_total_ms: Optional[float] = None
    p50_total_ms: Optional[float] = None
    p95_total_ms: Optional[float] = None
    p50_ttft_ms: Optional[float] = None
    retry_rate: float = 0.0  # share of runs that retried retrieval at least once
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost_usd: float = 0.0


class RunSummary(RunMetrics):
    by_intent: dict[str, int] = Field(default_factory=dict)
    by_mode: dict[str, RunMetrics] = Field(default_factory=dict)


class AgentRunList(BaseModel):
    runs: List[AgentRunRead] = Field(default_factory=list)
    summary: RunSummary


class SummarizeRequest(BaseModel):
    messages: List[Message]
    conversation_id: Optional[uuid.UUID] = None
    create_memory: bool = True
    tags: List[str] = Field(default_factory=list)


class UpdateProfileRequest(BaseModel):
    profile_picture: Optional[str] = None
    username: Optional[str] = None


class ConversationUpdate(BaseModel):
    title: Optional[str] = None


class TitleFromMessageRequest(BaseModel):
    first_message: str


class MemoryMutationQueue(BaseModel):
    id: uuid.UUID
    payload: ReflectionOutput
    status: Literal["pending", "processing", "done", "failed", "discarded"]
    before_memory_ids: List[uuid.UUID] = Field(default_factory=list)
    after_memory_ids: List[uuid.UUID] = Field(default_factory=list)
    retry_count: int = 0
    created_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
