"""Typed contracts for Coherence's custom async agent harness."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from typing import Any, Literal, Union
import uuid

from pydantic import BaseModel, Field, field_validator

from app.utils.ids import uuid7

AgentMode = Literal["pipeline", "agentic"]
IntentType = Literal["general_knowledge", "personal", "ambiguous"]
TimeRangeLiteral = Literal["today", "last_week", "last_month", "last_year", "all"]


# ---------------------------------------------------------------------------
# Structured LLM output schemas
# ---------------------------------------------------------------------------


class StructuredQueryFilters(BaseModel):
    """Typed retrieval filters emitted by query analysis and executed against Postgres."""

    time_range: OptionalTimeRange = None
    memory_category: Literal["fact", "preference", "event"] | None = None
    memory_type: Literal["explicit", "implicit"] | None = None
    kind: Literal["semantic", "episodic", "procedural", "core"] | None = None
    tags: list[str] = Field(default_factory=list)


OptionalTimeRange = TimeRangeLiteral | None
StructuredQueryFilters.model_rebuild()


class QueryAnalysisOutput(BaseModel):
    intent: IntentType
    retrieval_query: str | None = None
    filters: StructuredQueryFilters = Field(default_factory=StructuredQueryFilters)


class ReflectionOutput(BaseModel):
    action: Literal["none", "create", "update", "merge"]
    reasoning: str
    memory_content: str | None = None
    target_memory_ids: list[str] = Field(default_factory=list)
    memory_category: Literal["fact", "preference", "event"] | None = None
    tags: list[str] = Field(default_factory=list)
    conversation_id: str | None = None
    importance_score: float = 5.0
    kind: Literal["semantic", "episodic", "procedural", "core"] | None = None

    @field_validator("importance_score")
    @classmethod
    def clamp_importance(cls, value: float) -> float:
        return min(10.0, max(1.0, value))


class ReflectionBatchOutput(BaseModel):
    actions: list[ReflectionOutput]


class ReflectionInput(BaseModel):
    user_id: uuid.UUID
    user_message: str
    assistant_response: str
    retrieval_results: list[dict[str, Any]]
    conversation_id: uuid.UUID
    trigger_run_id: uuid.UUID | None = None
    online_memory_changes: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Provider & usage primitives
# ---------------------------------------------------------------------------


@dataclass
class UsageStats:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0

    def add(self, other: UsageStats | None) -> None:
        if other is None:
            return
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cost_usd += other.cost_usd


@dataclass
class ToolCall:
    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ProviderTurnResult:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: UsageStats = field(default_factory=UsageStats)
    raw_output_items: list[dict[str, Any]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Typed RunEvent union (feeds both SSE X-Ray streaming and AgentRunRecorder)
# ---------------------------------------------------------------------------


class BaseRunEvent(BaseModel):
    event: str
    run_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def to_sse(self) -> str:
        payload = self.model_dump(mode="json")
        return f"event: {self.event}\ndata: {json.dumps(payload)}\n\n"


class RunStartedEvent(BaseRunEvent):
    event: Literal["run_started"] = "run_started"
    mode: AgentMode
    conversation_id: str


class StepStartedEvent(BaseRunEvent):
    event: Literal["step_started"] = "step_started"
    step_name: str
    step_order: int


class StepFinishedEvent(BaseRunEvent):
    event: Literal["step_finished"] = "step_finished"
    step_name: str
    step_order: int
    duration_ms: float
    metadata: dict[str, Any] = Field(default_factory=dict)


class IntentClassifiedEvent(BaseRunEvent):
    event: Literal["intent_classified"] = "intent_classified"
    intent: IntentType
    retrieval_query: str | None = None
    filters: dict[str, Any] = Field(default_factory=dict)
    attempt: int = 0


class RetrievedMemorySummary(BaseModel):
    id: str
    content: str
    similarity: float
    rrf_score: float = 0.0
    composite_score: float | None = None
    via_graph: bool = False
    memory_type: str = "implicit"
    memory_category: str | None = None
    tags: list[str] = Field(default_factory=list)


class MemoriesRetrievedEvent(BaseRunEvent):
    event: Literal["memories_retrieved"] = "memories_retrieved"
    query: str
    attempt: int = 0
    count: int = 0
    memories: list[RetrievedMemorySummary] = Field(default_factory=list)


class RetryTriggeredEvent(BaseRunEvent):
    event: Literal["retry_triggered"] = "retry_triggered"
    retry_count: int
    reason: str
    previous_query: str | None = None


class ToolCalledEvent(BaseRunEvent):
    event: Literal["tool_called"] = "tool_called"
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    step: int = 0


class ToolResultEvent(BaseRunEvent):
    event: Literal["tool_result"] = "tool_result"
    tool_name: str
    summary: str
    result_count: int = 0
    step: int = 0


class CompactionTriggeredEvent(BaseRunEvent):
    event: Literal["compaction_triggered"] = "compaction_triggered"
    messages_compacted: int
    tokens_before: int
    tokens_after: int


class TokenDeltaEvent(BaseRunEvent):
    event: Literal["token_delta"] = "token_delta"
    delta: str


class RunCompletedEvent(BaseRunEvent):
    event: Literal["run_completed"] = "run_completed"
    mode: AgentMode
    intent: IntentType | None = None
    retrieval_query: str | None = None
    retry_count: int = 0
    total_ms: float
    ttft_ms: float | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    retrieved_memories: list[RetrievedMemorySummary] = Field(default_factory=list)


class RunErrorEvent(BaseRunEvent):
    event: Literal["run_error"] = "run_error"
    error: str


RunEvent = Union[
    RunStartedEvent,
    StepStartedEvent,
    StepFinishedEvent,
    IntentClassifiedEvent,
    MemoriesRetrievedEvent,
    RetryTriggeredEvent,
    ToolCalledEvent,
    ToolResultEvent,
    CompactionTriggeredEvent,
    TokenDeltaEvent,
    RunCompletedEvent,
    RunErrorEvent,
]


# ---------------------------------------------------------------------------
# RunConfig & mutable TurnState
# ---------------------------------------------------------------------------


@dataclass
class RunConfig:
    user_id: uuid.UUID
    conversation_id: uuid.UUID
    user_message: str
    mode: AgentMode = "pipeline"
    max_retrieval_retries: int = 2
    min_rerank_score: float = 0.03
    max_agentic_steps: int = 4
    max_context_tokens: int = 12_000
    keep_recent_messages: int = 8
    step_timeout_seconds: float = 45.0
    run_id: uuid.UUID = field(default_factory=uuid7)


@dataclass
class TurnState:
    config: RunConfig
    conversation_messages: list[dict[str, str]] = field(default_factory=list)
    compacted_summary: str | None = None
    profile_block: str = ""
    intent: IntentType | None = None
    retrieval_query: str | None = None
    filters: StructuredQueryFilters = field(default_factory=StructuredQueryFilters)
    retry_count: int = 0
    retry_feedback: str | None = None
    retrieval_results: list[dict[str, Any]] = field(default_factory=list)
    online_memory_changes: list[str] = field(default_factory=list)
    assistant_chunks: list[str] = field(default_factory=list)
    usage: UsageStats = field(default_factory=UsageStats)
    ttft_ms: float | None = None
    step_counter: int = 0

    @property
    def assistant_response(self) -> str:
        return "".join(self.assistant_chunks)
