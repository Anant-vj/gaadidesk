"""Abstract interface and DTOs for the authoritative mock-tools HTTP client."""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.deadline import DeadlineBudget


class CustomerVehicle(BaseModel):
    """Vehicle record returned by GET /customer_lookup."""

    model_config = ConfigDict(extra="allow")

    reg_number: str
    model: str
    year: int | None = None
    last_service_date: str | None = None
    odometer_km: int | None = None
    insurance_expiry: str | None = None
    open_job: dict[str, object] | None = None


class CustomerProfile(BaseModel):
    """Customer record returned by GET /customer_lookup."""

    model_config = ConfigDict(extra="allow")

    customer_id: str
    name: str
    phones: list[str] = Field(default_factory=list)
    vehicles: list[CustomerVehicle] = Field(default_factory=list)
    pending_payment_inr: int | float | None = None


class CustomerMatchList(BaseModel):
    """Response from GET /customer_lookup?name=..."""

    model_config = ConfigDict(extra="allow")

    matches: list[CustomerProfile] = Field(default_factory=list)


class SlotAvailability(BaseModel):
    """Slot status returned by GET /slot_availability."""

    model_config = ConfigDict(extra="forbid")

    slot_id: str
    date: str
    window: str
    available: bool
    remaining: int


class SlotCheckResult(BaseModel):
    """Structured result of GET /slot_availability distinguishing 404 reasons."""

    model_config = ConfigDict(extra="forbid")

    slots: list[SlotAvailability] = Field(default_factory=list)
    reason: str | None = None  # e.g. "closed_sunday", "out_of_range", or None


class ToolCallStats(BaseModel):
    """Accurate retry and latency counters accumulated across mock-tools calls."""

    model_config = ConfigDict(extra="forbid")

    attempts: int = 0
    retries: int = 0
    http_503_count: int = 0
    tool_latency_ms: int = 0


class CreateTicketPayload(BaseModel):
    """Payload accepted by POST /create_ticket."""

    model_config = ConfigDict(extra="forbid")

    thread_id: str
    customer_id: str | None
    intent: str
    slot_id: str | None
    summary: str
    escalate: bool


class CreateTicketResponse(BaseModel):
    """Response returned by POST /create_ticket."""

    model_config = ConfigDict(extra="allow")

    ticket_id: str
    slot_id: str | None
    status: str
    idempotent_replay: bool = False


class MockToolsClientProtocol(Protocol):
    """Boundary separating deterministic orchestration from HTTP transport."""

    async def lookup_by_phone(
        self,
        phone: str,
        *,
        budget: DeadlineBudget | None = None,
        stats: ToolCallStats | None = None,
    ) -> CustomerProfile | None: ...

    async def lookup_by_reg_number(
        self,
        reg_number: str,
        *,
        budget: DeadlineBudget | None = None,
        stats: ToolCallStats | None = None,
    ) -> CustomerProfile | None: ...

    async def lookup_by_name(
        self,
        name: str,
        *,
        budget: DeadlineBudget | None = None,
        stats: ToolCallStats | None = None,
    ) -> CustomerMatchList: ...

    async def check_slot_availability(
        self,
        date: str,
        window: str | None = None,
        *,
        budget: DeadlineBudget | None = None,
        stats: ToolCallStats | None = None,
    ) -> SlotCheckResult: ...

    async def create_ticket(
        self,
        payload: CreateTicketPayload,
        *,
        idempotency_key: str,
        budget: DeadlineBudget | None = None,
        stats: ToolCallStats | None = None,
    ) -> CreateTicketResponse: ...
