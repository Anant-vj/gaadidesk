"""Internal processing result and advisor-facing metadata models.

Strictly isolated from TicketOutput so POST /process never leaks workspace fields.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.official import TicketOutput

EvidenceSourceType = Literal["customer_quote", "crm_record", "assistant_inference"]
ExecutionOutcome = Literal[
    "confirmed",
    "not_needed",
    "awaiting_customer",
    "rejected_409",
    "unresolved_503",
    "not_implemented",
]


class EvidenceSpan(BaseModel):
    """Grounded source span linking extracted interpretations back to original text."""

    model_config = ConfigDict(extra="forbid")

    field_name: str
    message_id: str | None = None
    start_char: int | None = Field(default=None, ge=0)
    end_char: int | None = Field(default=None, ge=0)
    quote: str
    source_type: EvidenceSourceType
    explanation: str = ""


class SupersededSlot(BaseModel):
    """Tracks earlier customer slot preferences replaced later in a multi-day thread."""

    model_config = ConfigDict(extra="forbid")

    message_id: str
    date_text: str
    resolved_date: str | None = None
    window: str | None = None
    superseded_by_message_id: str


class CRMSnapshot(BaseModel):
    """Minimal authorized dealership facts surfaced to the advisor workspace."""

    model_config = ConfigDict(extra="forbid")

    customer_id: str | None = None
    customer_name: str | None = None
    pending_payment_inr: int | float | None = None
    vehicle_count: int = 0
    matched_open_job_summary: str | None = None
    insurance_expiry: str | None = None


class TelemetryRecord(BaseModel):
    """Detailed internal telemetry distinguishing reported vs. estimated token usage."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    model: str
    llm_calls: int = Field(default=0, ge=0)
    retries: int = Field(default=0, ge=0)
    reported_prompt_tokens: int | None = Field(default=None, ge=0)
    reported_completion_tokens: int | None = Field(default=None, ge=0)
    reasoning_tokens: int | None = Field(default=None, ge=0)
    cached_tokens: int | None = Field(default=None, ge=0)
    tokens_estimated: bool = False
    processing_latency_ms: int = Field(default=0, ge=0)
    tool_latency_ms: int = Field(default=0, ge=0)
    execution_outcome: ExecutionOutcome = "not_implemented"


class AdvisorMetadata(BaseModel):
    """Plain-language advisor workspace metadata stored alongside strict TicketOutput."""

    model_config = ConfigDict(extra="forbid")

    next_step_label: str
    next_step_summary: str
    plain_explanation: str = ""
    reply_draft: str = ""
    reply_register: str = "plain"
    sales_follow_up_paused: bool = False
    superseded_slots: list[SupersededSlot] = Field(default_factory=list)
    evidence_spans: list[EvidenceSpan] = Field(default_factory=list)
    crm_snapshot: CRMSnapshot = Field(default_factory=CRMSnapshot)
    telemetry: TelemetryRecord


class EngineResult(BaseModel):
    """Unified output of the single shared core engine."""

    model_config = ConfigDict(extra="forbid")

    ticket: TicketOutput
    advisor_meta: AdvisorMetadata
