"""Single shared core processing engine used by POST /process and future cockpit/demo routes."""

from __future__ import annotations

import logging
import time
from typing import Literal

from app.config import Settings
from app.deadline import DeadlineBudget
from app.exceptions import (
    DailyQuotaExhaustedError,
    DeadlineExceededError,
    LLMProviderError,
    MockToolsConflictError,
    MockToolsError,
    MockToolsUnavailableError,
)
from app.llm.interface import LLMCallLedger, LLMRequest
from app.llm.prompts import build_semantic_prompts
from app.llm.schema import LLMSemanticExtraction, build_inlined_strict_json_schema
from app.llm.verifier import assess_verification_triggers
from app.pipeline.evidence import make_field_span
from app.pipeline.fallback import SemanticCandidate, extract_deterministic_fallback
from app.pipeline.hybrid import merge_hybrid_candidate
from app.pipeline.identity import resolve_identity
from app.pipeline.injection import analyze_injection
from app.pipeline.policy import evaluate_policy_before_booking, finalize_booking_state
from app.pipeline.preprocess import preprocess_thread
from app.pipeline.reply import compose_grounded_reply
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

_SEMANTIC_JSON_SCHEMA = build_inlined_strict_json_schema(LLMSemanticExtraction)


class ServiceDeskEngine:
    """Orchestrates the 3-stage Deterministic Sandwich with bounded LLM semantics."""

    def __init__(
        self,
        settings: Settings,
        tools: MockToolsClientProtocol,
        llm: object | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._settings = settings
        self._tools = tools
        self._llm = llm
        self._logger = logger or logging.getLogger("trackaroo_agent.engine")

    async def _run_bounded_llm(
        self,
        *,
        preprocessed,
        injection,
        identity,
        det_ref: SemanticCandidate,
        budget: DeadlineBudget,
        ledger: LLMCallLedger,
    ) -> tuple[SemanticCandidate, object, str]:
        """Run Pass 1 (+ optional Pass 2 verification) with safe fallback to deterministic."""
        if self._llm is None:
            return det_ref, identity, "deterministic-fallback"

        pacer = getattr(self._llm, "pacer", None)
        if pacer is not None and pacer.is_daily_exhausted():
            ledger.daily_quota_exhausted = True
            return det_ref, identity, "deterministic-fallback-daily-quota"

        if not budget.can_run_optional_inference(min_required_s=5.0):
            return det_ref, identity, "deterministic-fallback-deadline"

        sys_prompt, usr_prompt = build_semantic_prompts(preprocessed, injection, identity)
        req = LLMRequest(
            system_prompt=sys_prompt,
            user_prompt=usr_prompt,
            json_schema=_SEMANTIC_JSON_SCHEMA,
            schema_name="service_desk_semantic_extraction",
            temperature=0.0,
            max_output_tokens=1500,
        )

        try:
            if hasattr(self._llm, "generate_structured_with_telemetry"):
                resp, _, _ = await self._llm.generate_structured_with_telemetry(
                    req,
                    budget=budget,
                    mandatory=False,
                    operation_name="llm_primary",
                    ledger=ledger,
                )
            else:
                ledger.llm_calls += 1
                resp = await self._llm.generate_structured(req, budget=budget)
                ledger.record_success(resp)
            llm_out = LLMSemanticExtraction.model_validate(resp.parsed_json)
            active_model = resp.model
        except (
            DailyQuotaExhaustedError,
            DeadlineExceededError,
            LLMProviderError,
            ValueError,
        ) as exc:
            self._logger.warning(
                "Primary LLM unavailable; falling back deterministically",
                extra={"extra_data": {"reason": str(exc)}},
            )
            return det_ref, identity, "deterministic-fallback-provider-error"

        # Optional selective secondary verification (experimental triggers, zero arbitrary cap)
        plan = assess_verification_triggers(
            llm_out, det_ref, preprocessed, injection, identity
        )
        if (
            self._settings.enable_secondary_verification
            and plan.should_verify
            and budget.can_run_optional_inference(min_required_s=8.0)
            and not (pacer is not None and pacer.is_daily_exhausted())
        ):
            self._logger.info(
                "Running selective Pass 2 verification",
                extra={
                    "extra_data": {
                        "thread_id": preprocessed.thread_id,
                        "triggers": plan.triggers,
                    }
                },
            )
            _, verify_usr_prompt = build_semantic_prompts(
                preprocessed,
                injection,
                identity,
                verification_feedback=plan.audit_instruction,
            )
            verify_model = self._settings.effective_strong_model
            verify_req = LLMRequest(
                system_prompt=sys_prompt,
                user_prompt=verify_usr_prompt,
                json_schema=_SEMANTIC_JSON_SCHEMA,
                schema_name="service_desk_semantic_extraction",
                model_override=(
                    verify_model if verify_model != self._settings.llm_model else None
                ),
                temperature=0.0,
                max_output_tokens=1500,
            )
            try:
                if hasattr(self._llm, "generate_structured_with_telemetry"):
                    v_resp, _, _ = await self._llm.generate_structured_with_telemetry(
                        verify_req,
                        budget=budget,
                        mandatory=False,
                        operation_name="llm_verification",
                        ledger=ledger,
                    )
                else:
                    ledger.llm_calls += 1
                    v_resp = await self._llm.generate_structured(verify_req, budget=budget)
                    ledger.record_success(v_resp)
                llm_out = LLMSemanticExtraction.model_validate(v_resp.parsed_json)
                active_model = v_resp.model
            except (
                DailyQuotaExhaustedError,
                DeadlineExceededError,
                LLMProviderError,
                ValueError,
            ) as exc:
                self._logger.info(
                    "Optional verification skipped after error; keeping Pass 1",
                    extra={"extra_data": {"reason": str(exc)}},
                )

        merged_cand, refined_identity = merge_hybrid_candidate(
            llm_out=llm_out,
            llm_model_name=active_model,
            det_ref=det_ref,
            preprocessed=preprocessed,
            injection=injection,
            identity=identity,
        )
        return merged_cand, refined_identity, active_model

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
            expect_customer_lookup=bool(
                preprocessed.customer_sender_phones or preprocessed.plate_candidates
            ),
            expect_slot_check=expect_slot,
        )
        tool_stats = ToolCallStats()
        llm_ledger = LLMCallLedger()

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

        # Deterministic reference extraction (used for floor comparison & resilience fallback)
        det_ref = extract_deterministic_fallback(preprocessed, injection, identity)

        # Stage 2: Bounded LLM intelligence + optional targeted verification
        candidate, identity, used_model_label = await self._run_bounded_llm(
            preprocessed=preprocessed,
            injection=injection,
            identity=identity,
            det_ref=det_ref,
            budget=budget,
            ledger=llm_ledger,
        )

        # Stage 3a: Deterministic policy evaluation & verbatim evidence validation
        policy = evaluate_policy_before_booking(
            preprocessed, injection, identity, candidate
        )

        if not policy.authorize_slot_check:
            budget.release_operation("slot_availability")
            budget.release_operation("booking_conflict_fallback")

        # Stage 3b: Authoritative slot availability check (ONLY if eligible)
        chosen_slot_id: str | None = None
        booking_status: Literal["booked", "awaiting_customer", "not_needed"] = (
            policy.initial_booking_status  # type: ignore[assignment]
        )
        execution_outcome: ExecutionOutcome = (
            "awaiting_customer" if booking_status == "awaiting_customer" else "not_needed"
        )
        slot_reason: str | None = None
        open_windows: list[str] | None = None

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
                    slot_reason = slot_res.reason
                elif slot_res.slots and slot_res.slots[0].available and policy.authorize_booking:
                    chosen_slot_id = slot_res.slots[0].slot_id
                else:
                    booking_status = "awaiting_customer"
                    execution_outcome = "awaiting_customer"
                    if slot_res.slots and not slot_res.slots[0].available:
                        open_windows = []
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
                            except MockToolsError:
                                pass
            except MockToolsUnavailableError:
                booking_status = "awaiting_customer"
                execution_outcome = "unresolved_503"
            finally:
                budget.release_operation("slot_availability")
        else:
            budget.release_operation("slot_availability")

        if chosen_slot_id is None:
            budget.release_operation("booking_conflict_fallback")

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
                budget.release_operation("booking_conflict_fallback")
            except MockToolsConflictError:
                budget.release_operation("booking_conflict_fallback")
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
                budget.release_operation("booking_conflict_fallback")
                chosen_slot_id = None
                booking_status = "awaiting_customer"
                ticket_id = None
                execution_outcome = "unresolved_503"
        else:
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

        # Stage 3d: Finalize BookingInfo, grounded reply, TicketOutput, and AdvisorMetadata
        booking_info, final_needs_human, next_label, next_summary = finalize_booking_state(
            booking_status=booking_status,
            slot_id=chosen_slot_id,
            ticket_id=ticket_id,
            execution_outcome=execution_outcome,
            policy=policy,
        )

        final_draft = compose_grounded_reply(
            reply_core=candidate.proposed_reply_draft,
            register=candidate.reply_register,
            intent=candidate.intent,
            booking=booking_info,
            requested_slot=candidate.requested_slot,
            escalation=policy.escalation,
            execution_outcome=execution_outcome,
            slot_reason=slot_reason,
            open_windows=open_windows,
            sales_follow_up_paused=policy.sales_follow_up_paused,
        )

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
                llm_calls=llm_ledger.llm_calls,
                prompt_tokens=llm_ledger.prompt_tokens,
                completion_tokens=llm_ledger.completion_tokens,
            ),
        )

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
                model=used_model_label,
                llm_calls=llm_ledger.llm_calls,
                retries=tool_stats.retries + llm_ledger.retries,
                reported_prompt_tokens=(
                    None if llm_ledger.tokens_estimated else llm_ledger.prompt_tokens
                ),
                reported_completion_tokens=(
                    None if llm_ledger.tokens_estimated else llm_ledger.completion_tokens
                ),
                reasoning_tokens=(
                    llm_ledger.reasoning_tokens if llm_ledger.has_reasoning_tokens else None
                ),
                cached_tokens=(
                    llm_ledger.cached_tokens if llm_ledger.has_cached_tokens else None
                ),
                tokens_estimated=llm_ledger.tokens_estimated,
                processing_latency_ms=total_ms,
                tool_latency_ms=tool_stats.tool_latency_ms,
                execution_outcome=execution_outcome,
            ),
        )
        return EngineResult(ticket=ticket, advisor_meta=advisor_meta)
