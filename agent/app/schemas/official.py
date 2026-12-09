"""Strict Pydantic v2 models matching schema/thread.schema.json and schema/ticket.schema.json 1:1.

Never add confidence, reply_draft, explanation, or internal metadata fields here.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    Strict,
    StrictBool,
    StrictStr,
)

ChannelType = Literal["whatsapp", "sms"]
SenderType = Literal["customer", "dealer"]
MessageType = Literal["text", "voice_note_transcript", "forwarded"]

IntentType = Literal[
    "service_booking",
    "reschedule",
    "cancel",
    "pickup_drop",
    "complaint",
    "insurance_renewal",
    "payment_query",
    "status_query",
    "other",
]
IssueCategory = Literal[
    "periodic_service",
    "brakes",
    "ac",
    "engine",
    "electrical",
    "battery",
    "tyres",
    "body_paint",
    "noise_vibration",
    "other",
    "none",
]
UrgencyLevel = Literal["low", "medium", "high"]
MoodType = Literal["positive", "neutral", "frustrated", "angry"]
SlotWindow = Literal["morning", "afternoon", "evening"]
BookingStatus = Literal["booked", "awaiting_customer", "not_needed"]
EscalationReason = Literal["angry", "legal_threat", "safety_risk", "none"]
SalesInterest = Literal[
    "new_car", "exchange", "accessories", "extended_warranty", "none"
]

StrictNonNegInt = Annotated[int, Strict(), Field(ge=0)]


def _validate_iso_datetime(value: Any) -> datetime:
    """Reject numeric/bool coercion and require timezone-aware ISO-8601 date-time."""
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("datetime must include timezone offset")
        return value
    if not isinstance(value, str):
        raise ValueError("date-time must be an ISO-8601 string")
    raw = value.strip()
    if "T" not in raw and "t" not in raw:
        raise ValueError("date-time must include 'T' separator")
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"invalid ISO-8601 date-time: {exc}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("date-time must include timezone offset (RFC 3339)")
    return parsed


def _require_list(value: Any) -> list[Any]:
    """Reject non-list sequences (e.g. tuple/set/dict/str) from silently coercing."""
    if not isinstance(value, list):
        raise ValueError("expected JSON array (list)")
    return value


StrictIsoDatetime = Annotated[datetime, BeforeValidator(_validate_iso_datetime)]


class ThreadMessage(BaseModel):
    """Single message within schema/thread.schema.json."""

    model_config = ConfigDict(extra="forbid")

    id: StrictStr
    channel: ChannelType
    sender: SenderType
    phone: StrictStr
    ts: StrictIsoDatetime
    type: MessageType
    text: StrictStr


class ThreadInput(BaseModel):
    """Strict request contract matching schema/thread.schema.json."""

    model_config = ConfigDict(extra="forbid")

    thread_id: StrictStr
    dealership: StrictStr
    now: StrictIsoDatetime
    messages: Annotated[
        list[ThreadMessage],
        BeforeValidator(_require_list),
        Field(min_length=1),
    ]


class VehicleInfo(BaseModel):
    """Strict vehicle object within schema/ticket.schema.json."""

    model_config = ConfigDict(extra="forbid")

    model: StrictStr | None
    reg_number: StrictStr | None


class RequestedSlot(BaseModel):
    """Strict requested_slot object within schema/ticket.schema.json."""

    model_config = ConfigDict(extra="forbid")

    date: Annotated[StrictStr, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    window: SlotWindow


class BookingInfo(BaseModel):
    """Strict booking object within schema/ticket.schema.json."""

    model_config = ConfigDict(extra="forbid")

    status: BookingStatus
    slot_id: StrictStr | None
    ticket_id: StrictStr | None


class EscalationInfo(BaseModel):
    """Strict escalation object within schema/ticket.schema.json."""

    model_config = ConfigDict(extra="forbid")

    escalate: StrictBool
    reason: EscalationReason


class SalesLeadInfo(BaseModel):
    """Strict sales_lead object within schema/ticket.schema.json."""

    model_config = ConfigDict(extra="forbid")

    is_lead: StrictBool
    interest: SalesInterest
    evidence: Annotated[list[StrictStr], BeforeValidator(_require_list)]


class UsageInfo(BaseModel):
    """Strict LLM usage telemetry within schema/ticket.schema.json."""

    model_config = ConfigDict(extra="forbid")

    llm_calls: StrictNonNegInt
    prompt_tokens: StrictNonNegInt
    completion_tokens: StrictNonNegInt


class TicketOutput(BaseModel):
    """Strict response contract matching schema/ticket.schema.json 1:1."""

    model_config = ConfigDict(extra="forbid")

    thread_id: StrictStr
    customer_id: StrictStr | None
    intent: IntentType
    vehicle: VehicleInfo
    issue_category: IssueCategory
    urgency: UrgencyLevel
    mood: MoodType
    requested_slot: RequestedSlot | None
    booking: BookingInfo
    escalation: EscalationInfo
    sales_lead: SalesLeadInfo
    injection_detected: StrictBool
    needs_human: StrictBool
    usage: UsageInfo
