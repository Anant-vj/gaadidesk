"""Scoped persistence and admission for the GaadiDesk companion."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
from uuid import uuid4

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import joinedload

from app.schemas.internal import EngineResult
from app.storage.database import build_engine, build_session_factory, run_migrations
from app.storage.models import (
    AdvisorWorkspaceAction, Base, DemoSession, ProcessedThreadResult, WorkspaceConversation, utc_now,
)

from .catalog import SCENARIOS, build_thread, saved_result
from .config import DemoConfig
from .contracts import (
    ActionView, Actions, Assign, Conversation, Counts, EvidenceLocation, EvidenceView,
    FollowUp, Handover, JobView, QueueRow, QueueView, SaveDraft, SavedExample, SessionView,
    SetHandled, WorkspaceResult,
)
from .models import (
    Admission, COMPANION_TABLES, ConversationView, DemoSlot, DemoState, DemoTicket, ProcessingJob, RateEvent,
)

IDLE = timedelta(minutes=30)
LIFE = timedelta(hours=2)
RATE_WINDOW = timedelta(minutes=10)
JOB_LEASE = timedelta(minutes=3)
HOLD_REQUESTS = 8
JOB_ACTIVE = ("queued", "running")


class WorkspaceError(Exception):
    def __init__(self, status: int, code: str, message: str, *, revision: int | None = None):
        self.status = status
        self.code = code
        self.message = message
        self.revision = revision


@dataclass(frozen=True)
class Work:
    job_id: str
    scope: str
    generation: int
    thread: dict


def aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def expired(session: DemoSession, now: datetime) -> bool:
    return now >= aware(session.expires_at) or now - aware(session.last_active_at) >= IDLE


class WorkspaceStore:
    def __init__(self, config: DemoConfig):
        self.config = config
        url = config.database_url.get_secret_value()
        self.engine = build_engine(url)
        self.sessions = build_session_factory(self.engine)

    def migrate(self):
        run_migrations(self.engine)
        Base.metadata.create_all(self.engine, tables=COMPANION_TABLES)
        with self.sessions.begin() as db:
            if db.get(Admission, 1) is None:
                db.add(Admission(id=1))

    @contextmanager
    def atomic(self):
        # The shared row serializes short demo state changes across workers.
        # SQLite uses a write transaction up front because it ignores FOR UPDATE.
        with self.sessions() as db, db.begin():
            if self.engine.dialect.name == "sqlite":
                db.execute(text("BEGIN IMMEDIATE"))
            gate = db.scalar(select(Admission).where(Admission.id == 1).with_for_update())
            if gate is None:
                raise RuntimeError("GaadiDesk admission table was not initialized")
            yield db, gate

    def _active(self, db, scope, now):
        session = db.get(DemoSession, scope) if scope else None
        state = db.get(DemoState, scope) if session else None
        if not session or not state or expired(session, now):
            raise WorkspaceError(401, "SESSION_REQUIRED", "Open a new demo session.")
        if now - aware(session.last_active_at) >= timedelta(seconds=30):
            session.last_active_at = now
        return session, state

    def _session_view(self, session, state):
        return SessionView(expires_at=aware(session.expires_at), revision=state.generation, live_enabled=self.config.live)

    def _limit(self, db, visitor, kind, now, maximum):
        count = db.scalar(
            select(func.count()).select_from(RateEvent).where(
                RateEvent.visitor == visitor, RateEvent.kind == kind, RateEvent.at >= now - RATE_WINDOW,
            )
        )
        if count >= maximum:
            raise WorkspaceError(429, "DEMO_LIMIT", "The demo limit was reached. Try again later.")
        db.add(RateEvent(visitor=visitor, kind=kind, at=now))

    def _expire(self, db, gate, now):
        db.execute(delete(RateEvent).where(RateEvent.at < now - RATE_WINDOW))
        stale = db.scalars(select(ProcessingJob).where(
            ProcessingJob.status == "running", ProcessingJob.started_at < now - JOB_LEASE,
        ))
        for job in stale:
            job.status, job.error_code = "needs_review", "OUTCOME_UNCERTAIN"
        old = db.scalars(select(DemoSession).join(DemoState).where(
            (DemoSession.expires_at <= now) | (DemoSession.last_active_at <= now - IDLE),
        ).limit(self.config.max_sessions))
        for session in old:
            jobs = list(db.scalars(select(ProcessingJob).where(
                ProcessingJob.session_id == session.id, ProcessingJob.status.in_(JOB_ACTIVE),
            )))
            if any(job.status == "running" for job in jobs):
                continue
            for job in jobs:
                if job.status == "queued":
                    gate.requests_accounted -= job.reserved
            db.delete(session)
        db.flush()

    def start(self, scope, visitor):
        now = utc_now()
        with self.atomic() as (db, gate):
            self._expire(db, gate, now)
            if scope:
                try:
                    session, state = self._active(db, scope, now)
                    return session.id, self._session_view(session, state), False
                except WorkspaceError:
                    pass
            if db.scalar(select(func.count()).select_from(DemoState)) >= self.config.max_sessions:
                raise WorkspaceError(429, "DEMO_LIMIT", "The demo is busy. Try an example while a place opens.")
            self._limit(db, visitor, "session", now, 5)
            session = DemoSession(label="GaadiDesk synthetic session", expires_at=now + LIFE)
            db.add(session)
            db.flush()
            state = DemoState(session_id=session.id, generation=0, ticket_sequence=0)
            db.add(state)
            self._seed(db, session.id)
            return session.id, self._session_view(session, state), True

    def session(self, scope):
        with self.atomic() as (db, _):
            session, state = self._active(db, scope, utc_now())
            return self._session_view(session, state)

    def _seed(self, db, scope):
        for scenario in SCENARIOS:
            self._new_conversation(db, scope, scenario, "saved_example")
        for day in range(18, 24):
            appointment = date(2027, 1, day)
            for window in ("morning", "afternoon", "evening"):
                remaining = 0 if day == 22 and window == "afternoon" else 1
                db.add(DemoSlot(
                    session_id=scope, slot_id=f"GD-{day}-{window}",
                    date=appointment.isoformat(), window=window, capacity=1, booked=1 - remaining,
                ))

    @staticmethod
    def _save(db, conv, result: EngineResult):
        db.add(ProcessedThreadResult(
            conversation_id=conv.id, strict_ticket_json=result.ticket.model_dump(mode="json"),
            advisor_meta_json=result.advisor_meta.model_dump(mode="json"),
            execution_outcome=result.advisor_meta.telemetry.execution_outcome,
        ))
        conv.queue_bucket = "processed"
        conv.updated_at = utc_now()

    def _new_conversation(self, db, scope, scenario, source, custom=None):
        thread = build_thread(scenario, str(uuid4()), custom)
        last = max(message.ts for message in thread.messages).astimezone(timezone.utc)
        conversation = WorkspaceConversation(
            id=str(uuid4()), session_id=scope, thread_id=thread.thread_id, dealership=thread.dealership,
            thread_now=thread.now.isoformat(), messages_json=[m.model_dump(mode="json") for m in thread.messages],
            queue_bucket="queued" if source == "live_demo" else "processed",
            updated_at=last if source == "saved_example" else utc_now(),
        )
        db.add(conversation)
        db.flush()
        db.add(ConversationView(id=conversation.id, source=source, revision=0, scenario_id=scenario))
        db.add(AdvisorWorkspaceAction(conversation_id=conversation.id))
        if source == "saved_example":
            self._save(db, conversation, saved_result(scenario, conversation.thread_id))
            conversation.updated_at = last
        return conversation

    @staticmethod
    def _job_view(job, db=None):
        recovered = None
        if db is not None and job.status == "needs_review":
            thread_id = db.get(WorkspaceConversation, job.conversation_id).thread_id
            ticket = db.scalar(select(DemoTicket).where(DemoTicket.session_id == job.session_id, DemoTicket.thread_id == thread_id))
            if ticket:
                recovered = {"ticket_id": ticket.ticket_id, "slot_id": ticket.slot_id, "status": ticket.status}
        return JobView(id=job.id, conversation_id=job.conversation_id, source=(
            "live_demo" if job.started_at or job.reserved else "saved_example"
        ), status=job.status, error_code=job.error_code, recovered_ticket=recovered)

    def submit(self, scope, visitor, command, idempotency_key):
        now = utc_now()
        body_digest = hashlib.sha256(command.model_dump_json().encode()).hexdigest()
        with self.atomic() as (db, gate):
            _, state = self._active(db, scope, now)
            old = db.scalar(select(ProcessingJob).where(
                ProcessingJob.session_id == scope, ProcessingJob.idempotency_key == idempotency_key,
            ))
            if old:
                if body_digest != old.body_digest:
                    raise WorkspaceError(409, "IDEMPOTENCY_CONFLICT", "That request identifier has already been used.")
                return self._job_view(old)
            count = db.scalar(select(func.count()).select_from(WorkspaceConversation).where(
                WorkspaceConversation.session_id == scope,
            ))
            if count >= 40:
                raise WorkspaceError(429, "DEMO_LIMIT", "The demo queue is full. Reset it to add more examples.")
            if isinstance(command, SavedExample):
                conv = self._new_conversation(db, scope, command.example_id, command.source)
                job = ProcessingJob(session_id=scope, conversation_id=conv.id, generation=state.generation,
                                    idempotency_key=idempotency_key, body_digest=body_digest, status="completed")
            else:
                if not self.config.live:
                    raise WorkspaceError(503, "RETRY_LATER", "Live demo processing is temporarily unavailable.")
                if gate.requests_accounted + HOLD_REQUESTS > self.config.provider_request_cap:
                    raise WorkspaceError(429, "DEMO_LIMIT", "Live demo allowance is used. Try a saved example.")
                recent = db.scalar(select(func.count()).select_from(ProcessingJob).where(
                    ProcessingJob.session_id == scope, ProcessingJob.reserved > 0,
                    ProcessingJob.created_at >= now - RATE_WINDOW,
                ))
                queued = db.scalars(select(ProcessingJob.session_id).where(ProcessingJob.status == "queued")).all()
                if recent >= 3 or len(queued) >= 8 or scope in queued:
                    raise WorkspaceError(429, "DEMO_LIMIT", "The live queue is busy. Try again shortly.")
                self._limit(db, visitor, "live", now, 6)
                gate.requests_accounted += HOLD_REQUESTS
                conv = self._new_conversation(db, scope, command.scenario_id, command.source, command.synthetic_messages)
                job = ProcessingJob(session_id=scope, conversation_id=conv.id, generation=state.generation,
                                    idempotency_key=idempotency_key, body_digest=body_digest,
                                    status="queued", reserved=HOLD_REQUESTS)
            db.add(job)
            db.flush()
            return self._job_view(job, db)

    def read_job(self, scope, job_id):
        now = utc_now()
        with self.atomic() as (db, _):
            self._active(db, scope, now)
            job = db.get(ProcessingJob, job_id)
            if not job or job.session_id != scope:
                raise WorkspaceError(404, "NOT_FOUND", "This job is unavailable in your demo.")
            if job.status == "running" and now - aware(job.started_at) >= JOB_LEASE:
                job.status, job.error_code = "needs_review", "OUTCOME_UNCERTAIN"
            return self._job_view(job, db)

    def claim(self):
        now = utc_now()
        with self.atomic() as (db, gate):
            self._expire(db, gate, now)
            running = set(db.scalars(select(ProcessingJob.session_id).where(ProcessingJob.status == "running")))
            if len(running) >= 2:
                return None
            job = db.scalar(select(ProcessingJob).where(
                ProcessingJob.status == "queued", ProcessingJob.session_id.not_in(running),
            ).order_by(ProcessingJob.created_at, ProcessingJob.id).limit(1))
            if not job:
                return None
            conv = db.get(WorkspaceConversation, job.conversation_id)
            job.status, job.started_at = "running", now
            return Work(job.id, job.session_id, job.generation, {
                "thread_id": conv.thread_id, "now": conv.thread_now, "dealership": conv.dealership,
                "messages": conv.messages_json,
            })

    def finish(self, work, result: EngineResult | None):
        with self.atomic() as (db, gate):
            job = db.get(ProcessingJob, work.job_id)
            if job is None or job.status != "running":
                return
            if result is None:
                job.status, job.error_code = "needs_review", "OUTCOME_UNCERTAIN"
                return
            gate.requests_accounted -= job.reserved - min(job.reserved, result.ticket.usage.llm_calls)
            conv = db.get(WorkspaceConversation, job.conversation_id)
            self._save(db, conv, result)
            job.status = "completed"

    @staticmethod
    def _query(scope):
        return select(WorkspaceConversation, ConversationView, ProcessingJob).join(
            ConversationView, ConversationView.id == WorkspaceConversation.id,
        ).outerjoin(ProcessingJob, ProcessingJob.conversation_id == WorkspaceConversation.id).where(
            WorkspaceConversation.session_id == scope,
        ).options(joinedload(WorkspaceConversation.advisor_action), joinedload(WorkspaceConversation.processed_results))

    def _row(self, db, conversation, meta, job):
        result = self._result(conversation)
        action = self._actions(conversation)
        ticket = result.ticket if result else None
        latest = max(conversation.messages_json, key=lambda value: value["ts"])
        urgent = bool(ticket and ticket.escalation.escalate)
        sales = bool(ticket and ticket.sales_lead.is_lead)
        if action.handled:
            state = "handled"
        elif job and job.status in JOB_ACTIVE:
            state = "processing"
        elif job and job.status in ("needs_review", "failed"):
            state = "unavailable"
        elif ticket and (urgent or ticket.needs_human or ticket.booking.status == "awaiting_customer"):
            state = "needs_attention"
        elif ticket and ticket.booking.status == "booked":
            state = "booked"
        else:
            state = "new"
        return QueueRow(
            id=conversation.id, customer_display=result.advisor.crm_snapshot.customer_name if result else None,
            vehicle_display=ticket.vehicle.model if ticket else None, preview=latest["text"],
            state=state, updated_at=aware(conversation.updated_at), channel=latest["channel"],
            urgent=urgent, sales=sales, source=meta.source,
        )

    @staticmethod
    def _actions(conv):
        row = conv.advisor_action
        return Actions(
            draft=row.edited_reply_draft, assigned_to=row.assigned_advisor, handover_note=row.handover_notes,
            handover_status=row.handover_status, handled=row.reply_marked_handled,
            sales_followup=row.sales_followup_status,
        ) if row else Actions()

    @staticmethod
    def _result(conv):
        if not conv.processed_results:
            return None
        saved = conv.processed_results[0]
        result = EngineResult.model_validate({"ticket": saved.strict_ticket_json, "advisor_meta": saved.advisor_meta_json})
        original = {m["id"]: m["text"] for m in conv.messages_json}
        evidence = []
        for index, span in enumerate(result.advisor_meta.evidence_spans):
            location = None
            if span.message_id in original and span.start_char is not None and span.end_char is not None:
                message = original[span.message_id]
                if span.start_char < span.end_char <= len(message) and message[span.start_char:span.end_char] == span.quote:
                    location = EvidenceLocation(message_id=span.message_id, start_codepoint=span.start_char,
                                                end_codepoint=span.end_char)
            evidence.append(EvidenceView(
                id=f"source-{index}", field=span.field_name, source=span.source_type, quote=span.quote,
                explanation=span.explanation, span=location,
            ))
        return WorkspaceResult(ticket=result.ticket, advisor=result.advisor_meta, evidence=evidence)

    def queue(self, scope, category, query, cursor, limit):
        with self.atomic() as (db, _):
            self._active(db, scope, utc_now())
            rows = [self._row(db, *row) for row in db.execute(self._query(scope)).unique()]
        counts = Counts(
            all=len(rows), needs_attention=sum(row.state == "needs_attention" for row in rows),
            bookings=sum(row.state == "booked" for row in rows), sales=sum(row.sales for row in rows),
            handled=sum(row.state == "handled" for row in rows),
        )
        state = {"attention": "needs_attention", "bookings": "booked", "handled": "handled"}.get(category)
        term = query.casefold().strip()
        rows = [
            row for row in rows
            if (not state or row.state == state) and (category != "sales" or row.sales)
            and term in " ".join((row.customer_display or "", row.vehicle_display or "", row.preview)).casefold()
        ]
        rows.sort(key=lambda row: (row.urgent and row.state != "handled", row.updated_at, row.id), reverse=True)
        if cursor:
            position = next((i for i, row in enumerate(rows) if row.id == cursor), None)
            if position is None:
                raise WorkspaceError(422, "INVALID_CURSOR", "The queue changed. Refresh the list.")
            rows = rows[position + 1:]
        return QueueView(items=rows[:limit], counts=counts, next_cursor=rows[limit - 1].id if len(rows) > limit else None)

    def _one(self, db, scope, conv_id):
        row = db.execute(self._query(scope).where(WorkspaceConversation.id == conv_id)).unique().one_or_none()
        if row is None:
            raise WorkspaceError(404, "NOT_FOUND", "This conversation is unavailable in your demo.")
        return row

    def detail(self, scope, conv_id):
        with self.atomic() as (db, _):
            self._active(db, scope, utc_now())
            conv, meta, job = self._one(db, scope, conv_id)
            messages = [{key: value for key, value in row.items() if key != "phone"} for row in conv.messages_json]
            messages.sort(key=lambda message: (message["ts"], message["id"]))
            return Conversation(
                row=self._row(db, conv, meta, job), revision=meta.revision, messages=messages,
                job=self._job_view(job, db) if job else None, result=self._result(conv), actions=self._actions(conv),
            )

    def update(self, scope, conv_id, revision, command):
        with self.atomic() as (db, _):
            self._active(db, scope, utc_now())
            conv, meta, _ = self._one(db, scope, conv_id)
            if meta.revision != revision:
                raise WorkspaceError(412, "STALE_REVISION", "This conversation changed. Refresh before saving.",
                                     revision=meta.revision)
            action = conv.advisor_action
            if isinstance(command, SaveDraft):
                action.edited_reply_draft = command.draft
            elif isinstance(command, Assign):
                action.assigned_advisor = command.assigned_to
            elif isinstance(command, Handover):
                action.assigned_advisor = command.assigned_to
                action.handover_notes = command.note
                action.handover_status = "handed_over"
            elif isinstance(command, SetHandled):
                action.reply_marked_handled = command.value
            elif isinstance(command, FollowUp):
                result = self._result(conv)
                if not result or not result.ticket.sales_lead.is_lead or result.advisor.sales_follow_up_paused:
                    raise WorkspaceError(409, "FOLLOWUP_UNAVAILABLE", "Sales follow-up is unavailable for this case.")
                action.sales_followup_status = command.status
            meta.revision += 1
            return ActionView(revision=meta.revision, actions=self._actions(conv))

    def reset(self, scope, revision, idem):
        now = utc_now()
        with self.atomic() as (db, _):
            session, state = self._active(db, scope, now)
            if state.last_reset_key == idem:
                return self._session_view(session, state)
            if state.generation != revision:
                raise WorkspaceError(412, "STALE_REVISION", "Refresh the demo before resetting it.", revision=state.generation)
            if state.last_reset_at and now - aware(state.last_reset_at) < timedelta(minutes=1):
                raise WorkspaceError(429, "DEMO_LIMIT", "Wait one minute before resetting again.")
            if db.scalar(select(ProcessingJob.id).where(
                ProcessingJob.session_id == scope, ProcessingJob.status.in_(JOB_ACTIVE),
            ).limit(1)):
                raise WorkspaceError(409, "ACTIVE_JOB", "Wait for the active conversation before resetting.")
            for table in (DemoTicket, DemoSlot, WorkspaceConversation):
                db.execute(delete(table).where(table.session_id == scope))
            state.generation += 1
            state.ticket_sequence = 0
            state.last_reset_at, state.last_reset_key = now, idem
            self._seed(db, scope)
            return self._session_view(session, state)
