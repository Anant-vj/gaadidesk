"""Public workspace envelopes, separate from the official ticket schema."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.internal import AdvisorMetadata
from app.schemas.official import TicketOutput

ScenarioId = Literal["booking", "reschedule", "escalation", "sales", "safeguard"]
ExampleId = ScenarioId
Source = Literal["live_demo", "saved_example"]
State = Literal["new", "processing", "needs_attention", "booked", "handled", "unavailable"]
Filter = Literal["all", "attention", "bookings", "sales", "handled"]
JobStatus = Literal["queued", "running", "completed", "failed", "needs_review"]
SalesStatus = Literal["none", "queued", "done"]
AdvisorName = Literal["Asha Rao", "Nikhil Sen", "Workshop manager"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StartSession(Contract):
    version: Literal["demo-v1"]


class SessionView(Contract):
    expires_at: datetime
    revision: int
    live_enabled: bool


class ResetSession(Contract):
    revision: int = Field(ge=0)


class SavedExample(Contract):
    source: Literal["saved_example"]
    example_id: ExampleId


SyntheticText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class LiveExample(Contract):
    source: Literal["live_demo"]
    scenario_id: ScenarioId
    synthetic_messages: list[SyntheticText] | None = Field(default=None, min_length=1, max_length=5)


NewConversation = Annotated[SavedExample | LiveExample, Field(discriminator="source")]


class MessageView(Contract):
    id: str
    ts: datetime
    sender: Literal["customer", "dealer"]
    channel: Literal["whatsapp", "sms"]
    type: Literal["text", "voice_note_transcript", "forwarded"]
    text: str


class EvidenceLocation(Contract):
    message_id: str
    start_codepoint: int
    end_codepoint: int


class EvidenceView(Contract):
    id: str
    field: str
    source: Literal["customer_quote", "crm_record", "assistant_inference"]
    quote: str
    explanation: str
    span: EvidenceLocation | None


class WorkspaceResult(Contract):
    ticket: TicketOutput
    advisor: AdvisorMetadata
    evidence: list[EvidenceView]


class QueueRow(Contract):
    id: str
    customer_display: str | None
    vehicle_display: str | None
    preview: str
    state: State
    updated_at: datetime
    channel: Literal["whatsapp", "sms"]
    urgent: bool
    sales: bool
    source: Source


class Counts(Contract):
    all: int = 0
    needs_attention: int = 0
    bookings: int = 0
    sales: int = 0
    handled: int = 0


class QueueView(Contract):
    items: list[QueueRow]
    counts: Counts
    next_cursor: str | None


class RecoveredTicket(Contract):
    ticket_id: str
    slot_id: str | None
    status: Literal["booked", "open"]


class JobView(Contract):
    id: str
    conversation_id: str
    status: JobStatus
    source: Source
    error_code: str | None = None
    recovered_ticket: RecoveredTicket | None = None


class Actions(Contract):
    draft: str | None = None
    assigned_to: AdvisorName | None = None
    handover_note: str = ""
    handover_status: Literal["none", "handed_over"] = "none"
    handled: bool = False
    sales_followup: SalesStatus = "none"


class ActionView(Contract):
    revision: int
    actions: Actions


class Conversation(Contract):
    row: QueueRow
    revision: int
    messages: list[MessageView]
    job: JobView | None
    result: WorkspaceResult | None
    actions: Actions


class SaveDraft(Contract):
    type: Literal["save_draft"]
    draft: str = Field(max_length=2000)


class Assign(Contract):
    type: Literal["assign"]
    assigned_to: AdvisorName | None


class Handover(Contract):
    type: Literal["handover"]
    assigned_to: AdvisorName
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class SetHandled(Contract):
    type: Literal["set_handled"]
    value: bool


class FollowUp(Contract):
    type: Literal["sales_followup"]
    status: SalesStatus


Action = Annotated[SaveDraft | Assign | Handover | SetHandled | FollowUp, Field(discriminator="type")]
