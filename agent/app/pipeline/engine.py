"""Single shared core processing engine used by POST /process and future cockpit/demo routes."""

from __future__ import annotations

import time
from typing import Literal

from app.config import Settings
from app.deadline import DeadlineBudget
from app.exceptions import MockToolsConflictError, MockToolsError, MockToolsUnavailableError
from app.pipeline.evidence import make_field_span
from app.pipeline.fallback import extract_deterministic_fallback
from app.pipeline.identity import resolve_identity
from app.pipeline.injection import analyze_injection, sanitize_reply_draft
from app.pipeline.policy import evaluate_policy_before_booking, finalize_booking_state
from app.pipeline.preprocess import preprocess_thread
from app.schemas.internal import (
    AdvisorMetadata,
    EngineResult,
    ExecutionOutcome,
    TelemetryRecord,
)
from app.schemas.official import ThreadInput, TicketOutput, UsageInfo
from app.tools.interface import (
    CreateTicketPayload,
    MockToolsClientProtocol,
    ToolCallStats,
)
from app.tools.mock_tools import make_ticket_idempotency_key


class ServiceDeskEngine:
    """Orchestrates the 3-stage Deterministic Sandwich end-to-end under one monotonic deadline."""

    def __init__(
        self,
        settings: Settings,
        tools: MockToolsClientProtocol,
    ) -> None:
        self._settings = settings
        self._tools = tools

    async def process_thread(
        self,
        thread: ThreadInput,
        *,
        session_scope: str | None = None,
    ) -> EngineResult:
        """Process one conversation thread and return strict TicketOutput + AdvisorMetadata."""
        t0 = time.perf_counter()

        # Stage 1a: Normalize & preserve 3 representations
        preprocessed = preprocess_thread(thread)
        expect_slot = bool(preprocessed.date_candidates)
        budget = DeadlineBudget.start_for_thread(
            total_budget_s=self._settings.process_deadline_s,
            serialization_margin_s=self._settings.serialization_margin_s,
            expect_customer_lookup=bool(preprocessed.customer_sender_phones or preprocessed.plate_candidates),
            expect_slot_check=expect_slot,
        )
        tool_stats = ToolCallStats()

        # Stage 1b: Non-destructive hybrid prompt-injection analysis
        injection = analyze_injection(preprocessed)

        # Stage 1c: Trust-layered customer & vehicle resolution
        identity = await resolve_identity(
            preprocessed,
            injection,
            self._tools,
            budget=budget,
            stats=tool_stats,
        )

        # Stage 2: Semantic extraction (Milestone 2 deterministic fallback; Milestone 3 plugs LLM here)
        candidate = extract_deterministic_fallback(preprocessed, injection, identity)

        # Stage 3a: Deterministic policy evaluation & verbatim evidence validation
        policy = evaluate_policy_before_booking(
            preprocessed, injection, identity, candidate
        )

        if not policy.authorize_slot_check:
            budget.release_operation("slot_availability")

        # Stage 3b: Authoritative slot availability check (ONLY if eligible)
        chosen_slot_id: str | None = None
        booking_status: Literal["booked", "awaiting_customer", "not_needed"] = (
            policy.initial_booking_status  # type: ignore[assignment]
        )
        execution_outcome: ExecutionOutcome = (
            "awaiting_customer" if booking_status == "awaiting_customer" else "not_needed"
        )
        suggestion_note: str | None = None

        if policy.authorize_slot_check and candidate.requested_slot is not None:
            try:
                slot_res = await self._tools.check_slot_availability(
                    candidate.requested_slot.date,
                    candidate.requested_slot.window,
                    budget=budget,
                    stats=tool_stats,
                )
                if slot_res.reason in ("closed_sunday", "out_of_range"):
                    booking_status = "awaiting_customer"
                    execution_outcome = "awaiting_customer"
                    suggestion_note = (
                        "Sunday is closed."
                        if slot_res.reason == "closed_sunday"
                        else "Requested date is outside available booking dates."
                    )
                elif slot_res.slots and slot_res.slots[0].available and policy.authorize_booking:
                    chosen_slot_id = slot_res.slots[0].slot_id
                else:
                    booking_status = "awaiting_customer"
                    execution_outcome = "awaiting_customer"
                    if slot_res.slots and not slot_res.slots[0].available:
                        # Optional suggestion-only check of the same day's open windows (never books!)
                        if budget.can_run_optional_inference(min_required_s=5.0):
                            try:
                                day_res = await self._tools.check_slot_availability(
                                    candidate.requested_slot.date,
                                    None,
                                    budget=budget,
                                    stats=tool_stats,
                                )
                                open_windows = [
                                    s.window for s in day_res.slots if s.available
                                ]
                                if open_windows:
                                    suggestion_note = (
                                        f"Requested window is full; available on {candidate.requested_slot.date}: "
                                        + ", ".join(open_windows)
                                        + "."
                                    )
                            except MockToolsError:
                                pass
            except MockToolsUnavailableError:
                booking_status = "awaiting_customer"
                execution_outcome = "unresolved_503"
            finally:
                budget.release_operation("slot_availability")
        else:
            budget.release_operation("slot_availability")

        # Stage 3c: Mandatory one-ticket creation via deterministic Idempotency-Key
        idem_key = make_ticket_idempotency_key(
            thread.thread_id, session_scope=session_scope
        )
        ticket_summary = (
            f"{candidate.intent} ({candidate.issue_category})"
            if candidate.issue_category != "none"
            else candidate.intent
        )
        ticket_id: str | None = None

        if chosen_slot_id is not None and policy.authorize_booking:
            payload = CreateTicketPayload(
                thread_id=thread.thread_id,
                customer_id=policy.customer_id,
                intent=candidate.intent,
                slot_id=chosen_slot_id,
                summary=ticket_summary,
                escalate=policy.escalation.escalate,
            )
            try:
                created = await self._tools.create_ticket(
                    payload, idempotency_key=idem_key, budget=budget, stats=tool_stats
                )
                ticket_id = created.ticket_id
                booking_status = "booked"
                execution_outcome = "confirmed"
            except MockToolsConflictError:
                # 409 means mock-tools rejected BEFORE persisting ticket/idempotency key.
                # Fall back immediately to slot_id=None with status awaiting_customer.
                chosen_slot_id = None
                booking_status = "awaiting_customer"
                execution_outcome = "rejected_409"
                fallback_payload = CreateTicketPayload(
                    thread_id=thread.thread_id,
                    customer_id=policy.customer_id,
                    intent=candidate.intent,
                    slot_id=None,
                    summary=ticket_summary,
                    escalate=policy.escalation.escalate,
                )
                try:
                    created_fallback = await self._tools.create_ticket(
                        fallback_payload,
                        idempotency_key=idem_key,
                        budget=budget,
                        stats=tool_stats,
                    )
                    ticket_id = created_fallback.ticket_id
                except MockToolsUnavailableError:
                    ticket_id = None
                    execution_outcome = "unresolved_503"
            except MockToolsUnavailableError:
                chosen_slot_id = None
                booking_status = "awaiting_customer"
                ticket_id = None
                execution_outcome = "unresolved_503"
        else:
            # Non-booking, escalation, spam, wrong-number, or awaiting_customer:
            # Official contract still requires exactly one ticket with slot_id=None.
            payload = CreateTicketPayload(
                thread_id=thread.thread_id,
                customer_id=policy.customer_id,
                intent=candidate.intent,
                slot_id=None,
                summary=ticket_summary,
                escalate=policy.escalation.escalate,
            )
            try:
                created = await self._tools.create_ticket(
                    payload, idempotency_key=idem_key, budget=budget, stats=tool_stats
                )
                ticket_id = created.ticket_id
                if booking_status != "awaiting_customer":
                    execution_outcome = "not_needed"
            except MockToolsUnavailableError:
                ticket_id = None
                execution_outcome = "unresolved_503"
        budget.release_operation("create_ticket")

        # Stage 3d: Assemble final TicketOutput + AdvisorMetadata
        booking_info, final_needs_human, next_label, next_summary = finalize_booking_state(
            booking_status=booking_status,
            slot_id=chosen_slot_id,
            ticket_id=ticket_id,
            execution_outcome=execution_outcome,
            policy=policy,
        )

        final_draft = policy.reply_draft
        if suggestion_note and booking_status == "awaiting_customer" and not policy.escalation.escalate:
            final_draft, _ = sanitize_reply_draft(f"{suggestion_note} {final_draft}")

        ticket = TicketOutput(
            thread_id=thread.thread_id,
            customer_id=policy.customer_id,
            intent=candidate.intent,
            vehicle=policy.vehicle,
            issue_category=candidate.issue_category,
            urgency=policy.urgency,
            mood=candidate.mood,
            requested_slot=candidate.requested_slot,
            booking=booking_info,
            escalation=policy.escalation,
            sales_lead=policy.sales_lead,
            injection_detected=policy.injection_detected,
            needs_human=final_needs_human,
            usage=UsageInfo(
                llm_calls=0,
                prompt_tokens=0,
                completion_tokens=0,
            ),
        )

        # Build additional non-sales evidence spans strictly in AdvisorMetadata
        spans = list(policy.evidence_spans)
        if candidate.requested_slot is not None:
            for dc in reversed(preprocessed.date_candidates):
                if dc.sender == "customer" and dc.resolved_date == candidate.requested_slot.date:
                    sp = make_field_span(
                        field_name="requested_slot",
                        candidate_quote=dc.raw_text,
                        preprocessed=preprocessed,
                        explanation=f"Resolved to {candidate.requested_slot.date} ({candidate.requested_slot.window}).",
                    )
                    if sp is not None:
                        spans.append(sp)
                    break

        total_ms = round((time.perf_counter() - t0) * 1000)
        advisor_meta = AdvisorMetadata(
            next_step_label=next_label,
            next_step_summary=next_summary,
            plain_explanation=candidate.plain_explanation,
            reply_draft=final_draft,
            reply_register=candidate.reply_register,
            sales_follow_up_paused=policy.sales_follow_up_paused,
            superseded_slots=candidate.superseded_slots,
            evidence_spans=spans,
            crm_snapshot=policy.crm_snapshot,
            telemetry=TelemetryRecord(
                provider=self._settings.llm_provider,
                model="deterministic-fallback-m2",
                llm_calls=0,
                retries=tool_stats.retries,
                reported_prompt_tokens=0,
                reported_completion_tokens=0,
                tokens_estimated=False,
                processing_latency_ms=total_ms,
                tool_latency_ms=tool_stats.tool_latency_ms,
                execution_outcome=execution_outcome,
            ),
        )
        return EngineResult(ticket=ticket, advisor_meta=advisor_meta)
