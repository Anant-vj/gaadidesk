"""Repository layer encapsulating optional session-scoped advisor workspace state."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, sessionmaker

from app.exceptions import WorkspacePersistenceError
from app.schemas.internal import EngineResult
from app.schemas.official import ThreadInput
from app.storage.models import (
    AdvisorWorkspaceAction,
    DemoSession,
    EvidenceReference,
    ProcessedThreadResult,
    ProcessingTelemetry,
    WorkspaceConversation,
    utc_now,
)


class WorkspaceRepository:
    """SQLAlchemy-backed repository supporting SQLite locally and PostgreSQL in hosted mode."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create_session(
        self, *, label: str = "default", expires_at: datetime | None = None
    ) -> DemoSession:
        """Create a new isolated reviewer/workspace session."""
        with self._session_factory() as db:
            session_row = DemoSession(label=label, expires_at=expires_at)
            db.add(session_row)
            db.commit()
            db.refresh(session_row)
            return session_row

    def get_session(self, session_id: str) -> DemoSession | None:
        """Fetch an existing session by ID."""
        with self._session_factory() as db:
            return db.get(DemoSession, session_id)

    def delete_session(self, session_id: str) -> bool:
        """Delete a single isolated session and cascade all its workspace records."""
        with self._session_factory() as db:
            row = db.get(DemoSession, session_id)
            if row is None:
                return False
            db.delete(row)
            db.commit()
            return True

    def upsert_conversation(
        self,
        *,
        session_id: str,
        thread: ThreadInput,
        queue_bucket: str = "pending",
    ) -> WorkspaceConversation:
        """Store or update conversation thread messages scoped to a single DemoSession."""
        serialized_messages = [m.model_dump(mode="json") for m in thread.messages]
        thread_now_iso = thread.now.isoformat()

        with self._session_factory() as db:
            if db.get(DemoSession, session_id) is None:
                raise WorkspacePersistenceError(f"Unknown demo session: {session_id}")

            existing = db.scalar(
                select(WorkspaceConversation).where(
                    WorkspaceConversation.session_id == session_id,
                    WorkspaceConversation.thread_id == thread.thread_id,
                )
            )
            if existing is None:
                conv = WorkspaceConversation(
                    session_id=session_id,
                    thread_id=thread.thread_id,
                    dealership=thread.dealership,
                    thread_now=thread_now_iso,
                    messages_json=serialized_messages,
                    queue_bucket=queue_bucket,
                )
                db.add(conv)
                db.flush()
                db.add(AdvisorWorkspaceAction(conversation_id=conv.id))
                db.commit()
                db.refresh(conv)
                return conv

            existing.dealership = thread.dealership
            existing.thread_now = thread_now_iso
            existing.messages_json = serialized_messages
            existing.queue_bucket = queue_bucket
            existing.updated_at = utc_now()
            db.commit()
            db.refresh(existing)
            return existing

    def save_processing_result(
        self, *, conversation_id: str, result: EngineResult
    ) -> ProcessedThreadResult:
        """Persist strict TicketOutput, advisor metadata, evidence links, and telemetry."""
        with self._session_factory() as db:
            conv = db.get(WorkspaceConversation, conversation_id)
            if conv is None:
                raise WorkspacePersistenceError(
                    f"Unknown conversation_id: {conversation_id}"
                )

            proc = ProcessedThreadResult(
                conversation_id=conversation_id,
                strict_ticket_json=result.ticket.model_dump(mode="json"),
                advisor_meta_json=result.advisor_meta.model_dump(mode="json"),
                execution_outcome=result.advisor_meta.telemetry.execution_outcome,
            )
            db.add(proc)
            db.flush()

            for span in result.advisor_meta.evidence_spans:
                db.add(
                    EvidenceReference(
                        processed_result_id=proc.id,
                        field_name=span.field_name,
                        message_id=span.message_id,
                        start_char=span.start_char,
                        end_char=span.end_char,
                        quote=span.quote,
                        source_type=span.source_type,
                        explanation=span.explanation,
                    )
                )

            tel = result.advisor_meta.telemetry
            db.add(
                ProcessingTelemetry(
                    processed_result_id=proc.id,
                    provider=tel.provider,
                    model=tel.model,
                    llm_calls=tel.llm_calls,
                    retries=tel.retries,
                    reported_prompt_tokens=tel.reported_prompt_tokens,
                    reported_completion_tokens=tel.reported_completion_tokens,
                    reasoning_tokens=tel.reasoning_tokens,
                    cached_tokens=tel.cached_tokens,
                    tokens_estimated=tel.tokens_estimated,
                    processing_latency_ms=tel.processing_latency_ms,
                    tool_latency_ms=tel.tool_latency_ms,
                )
            )
            db.commit()
            db.refresh(proc)
            return proc

    def get_conversation_detail(
        self, *, session_id: str, thread_id: str
    ) -> dict[str, Any] | None:
        """Return conversation, latest processed result, evidence, telemetry, and advisor actions."""
        with self._session_factory() as db:
            conv = db.scalar(
                select(WorkspaceConversation)
                .options(
                    joinedload(WorkspaceConversation.advisor_action),
                    joinedload(WorkspaceConversation.processed_results).joinedload(
                        ProcessedThreadResult.evidence_references
                    ),
                    joinedload(WorkspaceConversation.processed_results).joinedload(
                        ProcessedThreadResult.telemetry
                    ),
                )
                .where(
                    WorkspaceConversation.session_id == session_id,
                    WorkspaceConversation.thread_id == thread_id,
                )
            )
            if conv is None:
                return None

            latest_proc = conv.processed_results[0] if conv.processed_results else None
            action = conv.advisor_action
            return {
                "conversation_id": conv.id,
                "session_id": conv.session_id,
                "thread_id": conv.thread_id,
                "dealership": conv.dealership,
                "thread_now": conv.thread_now,
                "queue_bucket": conv.queue_bucket,
                "messages": conv.messages_json,
                "latest_result": (
                    {
                        "id": latest_proc.id,
                        "ticket": latest_proc.strict_ticket_json,
                        "advisor_meta": latest_proc.advisor_meta_json,
                        "execution_outcome": latest_proc.execution_outcome,
                        "evidence_count": len(latest_proc.evidence_references),
                        "telemetry_provider": (
                            latest_proc.telemetry.provider
                            if latest_proc.telemetry
                            else None
                        ),
                    }
                    if latest_proc
                    else None
                ),
                "advisor_action": (
                    {
                        "assigned_advisor": action.assigned_advisor,
                        "handover_status": action.handover_status,
                        "handover_notes": action.handover_notes,
                        "edited_reply_draft": action.edited_reply_draft,
                        "reply_marked_handled": action.reply_marked_handled,
                        "sales_followup_status": action.sales_followup_status,
                    }
                    if action
                    else None
                ),
            }

    def list_session_conversations(self, *, session_id: str) -> list[dict[str, Any]]:
        """List all conversations belonging strictly to the specified session."""
        with self._session_factory() as db:
            rows = db.scalars(
                select(WorkspaceConversation)
                .where(WorkspaceConversation.session_id == session_id)
                .order_by(WorkspaceConversation.updated_at.desc())
            ).all()
            return [
                {
                    "conversation_id": r.id,
                    "thread_id": r.thread_id,
                    "queue_bucket": r.queue_bucket,
                    "dealership": r.dealership,
                    "message_count": len(r.messages_json),
                }
                for r in rows
            ]

    def update_advisor_action(
        self,
        *,
        session_id: str,
        thread_id: str,
        assigned_advisor: str | None = None,
        handover_status: str | None = None,
        handover_notes: str | None = None,
        edited_reply_draft: str | None = None,
        reply_marked_handled: bool | None = None,
        sales_followup_status: str | None = None,
    ) -> AdvisorWorkspaceAction:
        """Update advisor-owned workflow state while strictly verifying session ownership."""
        with self._session_factory() as db:
            conv = db.scalar(
                select(WorkspaceConversation)
                .options(joinedload(WorkspaceConversation.advisor_action))
                .where(
                    WorkspaceConversation.session_id == session_id,
                    WorkspaceConversation.thread_id == thread_id,
                )
            )
            if conv is None:
                raise WorkspacePersistenceError(
                    f"Conversation {thread_id} not found in session {session_id}"
                )

            action = conv.advisor_action
            if action is None:
                action = AdvisorWorkspaceAction(conversation_id=conv.id)
                db.add(action)

            if assigned_advisor is not None:
                action.assigned_advisor = assigned_advisor
            if handover_status is not None:
                action.handover_status = handover_status
            if handover_notes is not None:
                action.handover_notes = handover_notes
            if edited_reply_draft is not None:
                action.edited_reply_draft = edited_reply_draft
            if reply_marked_handled is not None:
                action.reply_marked_handled = reply_marked_handled
            if sales_followup_status is not None:
                action.sales_followup_status = sales_followup_status
            action.updated_at = utc_now()

            db.commit()
            db.refresh(action)
            return action
