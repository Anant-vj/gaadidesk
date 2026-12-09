"""SQLAlchemy 2.0 ORM models for optional advisor workspace persistence.

Strictly stores workspace state, advisor actions, evidence links, and telemetry.
Never creates an independent customer CRM or workshop bay booking authority.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    """Return string UUID4 identifier."""
    return str(uuid4())


class Base(DeclarativeBase):
    """Declarative base for workspace persistence tables."""


class DemoSession(Base):
    """Isolated reviewer or dealership workspace session."""

    __tablename__ = "demo_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    label: Mapped[str] = mapped_column(String(120), default="default")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    last_active_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )

    conversations: Mapped[list["WorkspaceConversation"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class WorkspaceConversation(Base):
    """Persisted thread messages and queue state scoped strictly to one DemoSession."""

    __tablename__ = "workspace_conversations"
    __table_args__ = (
        UniqueConstraint("session_id", "thread_id", name="uq_session_thread"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("demo_sessions.id", ondelete="CASCADE"), index=True
    )
    thread_id: Mapped[str] = mapped_column(String(128), index=True)
    dealership: Mapped[str] = mapped_column(String(255))
    thread_now: Mapped[str] = mapped_column(String(64))
    messages_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    queue_bucket: Mapped[str] = mapped_column(String(64), default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )

    session: Mapped["DemoSession"] = relationship(back_populates="conversations")
    processed_results: Mapped[list["ProcessedThreadResult"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="ProcessedThreadResult.created_at.desc()",
    )
    advisor_action: Mapped["AdvisorWorkspaceAction | None"] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        uselist=False,
    )


class ProcessedThreadResult(Base):
    """Stores strict TicketOutput JSON alongside separated internal AdvisorMetadata."""

    __tablename__ = "processed_thread_results"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_conversations.id", ondelete="CASCADE"), index=True
    )
    strict_ticket_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    advisor_meta_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    execution_outcome: Mapped[str] = mapped_column(String(32), default="not_implemented")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    conversation: Mapped["WorkspaceConversation"] = relationship(
        back_populates="processed_results"
    )
    evidence_references: Mapped[list["EvidenceReference"]] = relationship(
        back_populates="processed_result", cascade="all, delete-orphan"
    )
    telemetry: Mapped["ProcessingTelemetry | None"] = relationship(
        back_populates="processed_result",
        cascade="all, delete-orphan",
        uselist=False,
    )


class AdvisorWorkspaceAction(Base):
    """Legitimate advisor workflow state (assignments, handovers, drafts, sales tracking)."""

    __tablename__ = "advisor_workspace_actions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_conversations.id", ondelete="CASCADE"),
        unique=True,
        index=True,
    )
    assigned_advisor: Mapped[str | None] = mapped_column(String(120), nullable=True)
    handover_status: Mapped[str] = mapped_column(String(32), default="none")
    handover_notes: Mapped[str] = mapped_column(Text, default="")
    edited_reply_draft: Mapped[str | None] = mapped_column(Text, nullable=True)
    reply_marked_handled: Mapped[bool] = mapped_column(Boolean, default=False)
    sales_followup_status: Mapped[str] = mapped_column(String(32), default="none")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )

    conversation: Mapped["WorkspaceConversation"] = relationship(
        back_populates="advisor_action"
    )


class EvidenceReference(Base):
    """Grounded evidence links connecting extracted fields back to immutable messages."""

    __tablename__ = "evidence_references"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    processed_result_id: Mapped[str] = mapped_column(
        ForeignKey("processed_thread_results.id", ondelete="CASCADE"), index=True
    )
    field_name: Mapped[str] = mapped_column(String(64))
    message_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    start_char: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_char: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quote: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(String(32))
    explanation: Mapped[str] = mapped_column(Text, default="")

    processed_result: Mapped["ProcessedThreadResult"] = relationship(
        back_populates="evidence_references"
    )


class ProcessingTelemetry(Base):
    """Provider-reported or explicitly flagged estimated telemetry per run."""

    __tablename__ = "processing_telemetry"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    processed_result_id: Mapped[str] = mapped_column(
        ForeignKey("processed_thread_results.id", ondelete="CASCADE"),
        unique=True,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(128))
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    retries: Mapped[int] = mapped_column(Integer, default=0)
    reported_prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reported_completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reasoning_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cached_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_estimated: Mapped[bool] = mapped_column(Boolean, default=False)
    processing_latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    tool_latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    processed_result: Mapped["ProcessedThreadResult"] = relationship(
        back_populates="telemetry"
    )
