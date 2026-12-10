"""Companion tables sharing the existing advisor storage without changing grading migrations."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.storage.models import Base, new_uuid, utc_now


class Admission(Base):
    __tablename__ = "gaadidesk_admission"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requests_accounted: Mapped[int] = mapped_column(default=0)


class DemoState(Base):
    __tablename__ = "gaadidesk_state"
    session_id: Mapped[str] = mapped_column(ForeignKey("demo_sessions.id", ondelete="CASCADE"), primary_key=True)
    generation: Mapped[int] = mapped_column(default=0)
    ticket_sequence: Mapped[int] = mapped_column(default=0)
    last_reset_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_reset_key: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ConversationView(Base):
    __tablename__ = "gaadidesk_conversation"
    id: Mapped[str] = mapped_column(ForeignKey("workspace_conversations.id", ondelete="CASCADE"), primary_key=True)
    source: Mapped[str] = mapped_column(String(16))
    revision: Mapped[int] = mapped_column(default=0)
    scenario_id: Mapped[str] = mapped_column(String(20))


class ProcessingJob(Base):
    __tablename__ = "gaadidesk_job"
    __table_args__ = (UniqueConstraint("session_id", "idempotency_key", name="uq_gaadidesk_job_idempotency"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    session_id: Mapped[str] = mapped_column(ForeignKey("demo_sessions.id", ondelete="CASCADE"), index=True)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_conversations.id", ondelete="CASCADE"), unique=True
    )
    generation: Mapped[int]
    idempotency_key: Mapped[str] = mapped_column(String(64))
    body_digest: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), index=True)
    error_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reserved: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RateEvent(Base):
    __tablename__ = "gaadidesk_rate_event"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    visitor: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class DemoSlot(Base):
    __tablename__ = "gaadidesk_slot"
    session_id: Mapped[str] = mapped_column(ForeignKey("demo_sessions.id", ondelete="CASCADE"), primary_key=True)
    slot_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    date: Mapped[str] = mapped_column(String(10))
    window: Mapped[str] = mapped_column(String(12))
    capacity: Mapped[int]
    booked: Mapped[int] = mapped_column(default=0)


class DemoTicket(Base):
    __tablename__ = "gaadidesk_ticket"
    __table_args__ = (UniqueConstraint("session_id", "thread_id", name="uq_gaadidesk_ticket_thread"),)
    session_id: Mapped[str] = mapped_column(ForeignKey("demo_sessions.id", ondelete="CASCADE"), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(128))
    ticket_id: Mapped[str] = mapped_column(String(48))
    slot_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(12))


COMPANION_TABLES = [cls.__table__ for cls in (
    Admission, DemoState, ConversationView, ProcessingJob, RateEvent, DemoSlot, DemoTicket
)]
