from __future__ import annotations

import enum
from pgvector.sqlalchemy import HALFVEC
from sqlalchemy import (
    Column,
    Computed,
    DateTime,
    Enum as SQLEnum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base
from app.utils.ids import uuid7

EMBEDDING_DIM = 1536


class MemoryType(str, enum.Enum):
    EXPLICIT = "explicit"
    IMPLICIT = "implicit"


class MemoryKind(str, enum.Enum):
    SEMANTIC = "semantic"
    EPISODIC = "episodic"
    PROCEDURAL = "procedural"
    CORE = "core"


class MemorySource(str, enum.Enum):
    CHAT = "chat"
    MANUAL = "manual"
    MCP = "mcp"
    IMPORT = "import"
    CALENDAR = "calendar"
    PHOTO = "photo"


class MessageRole(str, enum.Enum):
    USER = "user"
    ASSISTANT = "assistant"


class UserModel(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    email = Column(String(255), nullable=False, unique=True, index=True)
    username = Column(String(120), nullable=False, unique=True, index=True)
    password = Column(String(255), nullable=True)
    profile_picture = Column(String(512), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    memories = relationship("MemoryModel", back_populates="user", cascade="all, delete-orphan")
    conversations = relationship("ConversationModel", back_populates="user", cascade="all, delete-orphan")
    api_keys = relationship("ApiKeyModel", back_populates="user", cascade="all, delete-orphan")


class ConversationModel(Base):
    __tablename__ = "conversations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    user = relationship("UserModel", back_populates="conversations")
    messages = relationship("MessageModel", back_populates="conversation", cascade="all, delete-orphan")
    compactions = relationship("ConversationCompactionModel", back_populates="conversation", cascade="all, delete-orphan")
    memories = relationship("MemoryModel", back_populates="conversation")


class MessageModel(Base):
    __tablename__ = "messages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    conversation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role = Column(SQLEnum(MessageRole, name="message_role", values_callable=lambda x: [e.value for e in x]), nullable=False)
    content = Column(Text, nullable=False)
    content_tsv = Column(
        TSVECTOR,
        Computed("to_tsvector('english', content)", persisted=True),
        nullable=False,
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    conversation = relationship("ConversationModel", back_populates="messages")


class ConversationCompactionModel(Base):
    __tablename__ = "conversation_compactions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    conversation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    up_to_message_id = Column(UUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL"), nullable=True)
    summary = Column(Text, nullable=False)
    token_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    conversation = relationship("ConversationModel", back_populates="compactions")


class MemoryModel(Base):
    __tablename__ = "memories"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    conversation_id = Column(UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True)

    content = Column(Text, nullable=False)
    summary_long = Column(Text, nullable=True)

    # Dense float16 vector (pgvector HALFVEC) + auto-maintained TSVECTOR for BM25/FTS
    embedding = Column(HALFVEC(EMBEDDING_DIM), nullable=False)
    content_tsv = Column(
        TSVECTOR,
        Computed("to_tsvector('english', content)", persisted=True),
        nullable=False,
    )

    # Cognitive taxonomy & provenance
    memory_type = Column(
        SQLEnum(MemoryType, name="memory_type", values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=MemoryType.IMPLICIT,
    )
    kind = Column(
        SQLEnum(MemoryKind, name="memory_kind", values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=MemoryKind.SEMANTIC,
    )
    memory_category = Column(String(32), nullable=True, index=True)
    source = Column(
        SQLEnum(MemorySource, name="memory_source", values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=MemorySource.CHAT,
    )
    tags = Column(ARRAY(String), nullable=False, server_default=text("'{}'::varchar[]"), default=list)

    # Scoring & reinforcement
    importance_score = Column(Float, nullable=False, default=5.0, server_default=text("5.0"))
    confidence = Column(Float, nullable=False, default=1.0, server_default=text("1.0"))
    access_count = Column(Integer, nullable=False, default=0, server_default=text("0"))
    last_accessed_at = Column(DateTime(timezone=True), nullable=True)

    # Bi-temporal validity (world time) & immutable version chain (system time)
    valid_from = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    valid_to = Column(DateTime(timezone=True), nullable=True)
    archived_at = Column(DateTime(timezone=True), nullable=True)
    superseded_by_id = Column(UUID(as_uuid=True), ForeignKey("memories.id", ondelete="SET NULL"), nullable=True, index=True)
    superseded_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    user = relationship("UserModel", back_populates="memories")
    conversation = relationship("ConversationModel", back_populates="memories")

    __table_args__ = (
        Index(
            "ix_memories_user_active_created",
            "user_id",
            "created_at",
            postgresql_where=text("superseded_by_id IS NULL"),
        ),
        Index("ix_memories_tags_gin", "tags", postgresql_using="gin"),
    )


class EntityModel(Base):
    __tablename__ = "entities"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    canonical_name = Column(String(255), nullable=False)
    entity_type = Column(String(64), nullable=False, default="concept")
    aliases = Column(ARRAY(String), nullable=False, server_default=text("'{}'::varchar[]"), default=list)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "canonical_name", name="uq_entities_user_canonical_name"),
    )


class MemoryEdgeModel(Base):
    __tablename__ = "memory_edges"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("entities.id", ondelete="CASCADE"), nullable=False, index=True)
    predicate = Column(String(128), nullable=False)
    object_id = Column(UUID(as_uuid=True), ForeignKey("entities.id", ondelete="CASCADE"), nullable=False, index=True)
    memory_id = Column(UUID(as_uuid=True), ForeignKey("memories.id", ondelete="CASCADE"), nullable=False, index=True)
    valid_from = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    valid_to = Column(DateTime(timezone=True), nullable=True)
    confidence = Column(Float, nullable=False, default=1.0, server_default=text("1.0"))
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class MemoryMutationQueueModel(Base):
    __tablename__ = "memory_mutation_queue"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    payload = Column(JSONB, nullable=False)
    status = Column(String(20), nullable=False, default="pending", index=True)
    before_memory_ids = Column(ARRAY(UUID(as_uuid=True)), nullable=False, server_default=text("'{}'::uuid[]"), default=list)
    after_memory_ids = Column(ARRAY(UUID(as_uuid=True)), nullable=False, server_default=text("'{}'::uuid[]"), default=list)
    trigger_run_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    retry_count = Column(Integer, nullable=False, default=0, server_default=text("0"))
    next_retry_at = Column(DateTime(timezone=True), nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)


class AgentRunModel(Base):
    __tablename__ = "agent_runs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    conversation_id = Column(UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True)
    mode = Column(String(32), nullable=False, default="pipeline")
    intent = Column(String(32), nullable=True)
    retrieval_query = Column(Text, nullable=True)
    retry_count = Column(Integer, nullable=False, default=0, server_default=text("0"))
    retrieved_memories = Column(JSONB, nullable=False, server_default=text("'[]'::jsonb"), default=list)
    total_ms = Column(Float, nullable=True)
    ttft_ms = Column(Float, nullable=True)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    cost_usd = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    steps = relationship("AgentRunStepModel", back_populates="run", cascade="all, delete-orphan")


class AgentRunStepModel(Base):
    __tablename__ = "agent_run_steps"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    run_id = Column(UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    step_name = Column(String(64), nullable=False, index=True)
    step_order = Column(Integer, nullable=False, default=0)
    started_at = Column(DateTime(timezone=True), nullable=False)
    duration_ms = Column(Float, nullable=False)
    step_metadata = Column("metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb"), default=dict)

    run = relationship("AgentRunModel", back_populates="steps")


class ApiKeyModel(Base):
    __tablename__ = "api_keys"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    key_prefix = Column(String(16), nullable=False, index=True)
    key_hash = Column(String(64), nullable=False, unique=True)
    scopes = Column(ARRAY(String), nullable=False, server_default=text("'{memory:read,memory:write}'::varchar[]"), default=lambda: ["memory:read", "memory:write"])
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("UserModel", back_populates="api_keys")
