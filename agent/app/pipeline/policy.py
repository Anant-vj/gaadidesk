"""Deterministic business policy gate implementing ADR-003 and ADR-004."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict, Field

from app.pipeline.evidence import reconstruct_customer_evidence
from app.pipeline.fallback import SemanticCandidate
from app.pipeline.identity import IdentityResolution
from app.pipeline.injection import InjectionAnalysis, sanitize_reply_draft
from app.pipeline.preprocess import PreprocessedThread
from app.schemas.internal import (
    AdvisorMetadata,
    CRMSnapshot,
    EvidenceSpan,
    ExecutionOutcome,
)
from app.schemas.official import (
    BookingInfo,
    EscalationInfo,
    EscalationReason,
    SalesLeadInfo,
    UrgencyLevel,
    VehicleInfo,
)

ESCALATION_PRIORITY: dict[EscalationReason, int] = {
    "legal_threat": 3,
    "safety_risk": 2,
    "angry": 1,
    "none": 0,
}


class PolicyDecision(BaseModel):
    """Validated business decision before and after tool execution."""

    model_config = ConfigDict(extra="forbid")

    customer_id: str | None
    vehicle: VehicleInfo
    urgency: UrgencyLevel
    escalation: EscalationInfo
    sales_lead: SalesLeadInfo
    injection_detected: bool
    needs_human: bool
    authorize_slot_check: bool
    authorize_booking: bool
    initial_booking_status: str  # "awaiting_customer" | "not_needed"
    evidence_spans: list[EvidenceSpan] = Field(default_factory=list)
    crm_snapshot: CRMSnapshot
    next_step_label: str
    next_step_summary: str
    reply_draft: str
    sales_follow_up_paused: bool


def compute_urgency(
    preprocessed: PreprocessedThread,
    candidate: SemanticCandidate,
    identity: IdentityResolution,
    *,
    escalate: bool,
) -> UrgencyLevel:
    """Calibrate urgency strictly against thread.now, deadlines, CRM expiry, and LLM semantics."""
    if escalate:
        return "high"

    now_date = datetime.fromisoformat(preprocessed.now_iso).date()
    customer_text = " ".join(
        m.normalized_text for m in preprocessed.messages if m.original.sender == "customer"
    ).lower()

    is_llm = candidate.extraction_source.startswith("llm:")

    if candidate.requested_slot is not None:
        try:
            slot_date = date.fromisoformat(candidate.requested_slot.date)
            delta = (slot_date - now_date).days
            if delta <= 1:
                return "high"
            if delta <= 6:
                return "medium"
            return "low"
        except ValueError:
            pass

    if candidate.intent == "insurance_renewal" and identity.authorized_for_private_crm and identity.matched_insurance_expiry:
        try:
            exp_date = date.fromisoformat(identity.matched_insurance_expiry)
            if (exp_date - now_date).days <= 1:
                return "high"
        except ValueError:
            pass

    if is_llm:
        # Preserve semantic LLM urgency instead of letting casual "kal"/"today" in wrong-number
        # or negated sentences force high urgency; still guard active vehicle breakdowns.
        if (
            candidate.intent != "other"
            and any(w in customer_text for w in ("stuck", "breakdown", "stranded"))
        ):
            return "high"
        if candidate.urgency_hint in ("low", "medium", "high"):
            return candidate.urgency_hint  # type: ignore[return-value]

    if any(w in customer_text for w in ("stuck", "breakdown", "stranded", "today", "aaj", "tomorrow", "kal")) and not (
        "koi jaldi nahi" in customer_text or "no rush" in customer_text
    ):
        return "high"
    if any(w in customer_text for w in ("this week", "is hafte", "weekend")):
        return "medium"
    if any(w in customer_text for w in ("no rush", "koi jaldi nahi", "next month")):
        return "low"
    return "medium" if candidate.slot_clarification_needed else "low"


def evaluate_policy_before_booking(
    preprocessed: PreprocessedThread,
    injection: InjectionAnalysis,
    identity: IdentityResolution,
    candidate: SemanticCandidate,
) -> PolicyDecision:
    """Apply escalation, identity, booking authorization, abstention, and sales policies."""
    # 1. Escalation validation & priority enforcement (legal_threat > safety_risk > angry)
    esc_escalate = candidate.escalate
    esc_reason: EscalationReason = candidate.escalation_reason if esc_escalate else "none"
    if not esc_escalate:
        esc_reason = "none"

    # 2. Urgency strictly grounded in thread.now & escalation
    urgency = compute_urgency(preprocessed, candidate, identity, escalate=esc_escalate)

    # 3. Injection flag (hybrid: deterministic high-precision OR semantic)
    injection_detected = bool(
        injection.deterministic_injection_detected or candidate.semantic_injection_detected
    )

    # 4. Verbatim sales lead reconstruction from immutable originals
    verified_quotes, lead_spans = reconstruct_customer_evidence(
        candidate.sales_quote_candidates, preprocessed
    )
    if candidate.sales_is_lead and verified_quotes:
        sales_lead = SalesLeadInfo(
            is_lead=True,
            interest=candidate.sales_interest if candidate.sales_interest != "none" else "new_car",
            evidence=verified_quotes,
        )
    else:
        sales_lead = SalesLeadInfo(is_lead=False, interest="none", evidence=[])
        lead_spans = []

    sales_paused = bool(sales_lead.is_lead and (esc_escalate or candidate.mood == "angry"))

    # 5. Vehicle object honoring canonical model from CRM when verified
    vehicle = VehicleInfo(
        model=identity.vehicle_model,
        reg_number=identity.vehicle_reg_number,
    )

    # 6. Booking authorization gate (independent from escalation & needs_human)
    booking_eligible_intent = candidate.intent in {"service_booking", "reschedule"} or (
        candidate.intent == "pickup_drop" and candidate.wants_workshop_slot
    )
    has_concrete_slot = candidate.requested_slot is not None
    identity_safe_for_booking = not identity.customer_ambiguous and not identity.vehicle_ambiguous

    authorize_booking = bool(
        booking_eligible_intent
        and has_concrete_slot
        and not esc_escalate
        and identity_safe_for_booking
    )
    authorize_slot_check = bool(booking_eligible_intent and has_concrete_slot)

    # Policy for mixed escalation + slot request (ADR-004):
    # Preserve requested_slot and set awaiting_customer so service manager reviews before booking.
    if booking_eligible_intent:
        initial_booking_status = "awaiting_customer"
    else:
        initial_booking_status = "not_needed"

    # 7. Calibrated selective abstention (do NOT equate escalate with needs_human,
    #    and do NOT abstain solely because a clear slot ask lacks a window -> awaiting_customer handles that)
    material_flags = {
        "ambiguous_customer_identity",
        "ambiguous_vehicle",
        "contradictory_intents",
        "conflicting_preferences",
        "ambiguous_temporal",
        "insufficient_context",
        "fallback_low_confidence_intent",
        "ambiguous_security_signal_requires_review",
    }
    needs_human = bool(
        identity.customer_ambiguous
        or identity.vehicle_ambiguous
        or (set(candidate.uncertainty_reasons) & material_flags)
    )

    # 8. Minimal authorized CRM snapshot for advisor cockpit only
    crm_snapshot = CRMSnapshot(
        customer_id=identity.customer_id if identity.authorized_for_private_crm else None,
        customer_name=identity.customer_name if identity.authorized_for_private_crm else None,
        pending_payment_inr=(
            identity.pending_payment_inr if identity.authorized_for_private_crm else None
        ),
        vehicle_count=identity.vehicle_count,
        matched_open_job_summary=(
            str(identity.matched_open_job)
            if identity.authorized_for_private_crm and identity.matched_open_job
            else None
        ),
        insurance_expiry=(
            identity.matched_insurance_expiry if identity.authorized_for_private_crm else None
        ),
    )

    # 9. Next step & sanitized reply draft
    if esc_escalate:
        next_label = "Call Customer Immediately"
        next_summary = f"Urgent escalation ({esc_reason.replace('_', ' ')}). Automatic booking & sales pitches blocked."
        raw_draft = (
            "We sincerely apologise for the inconvenience. Our senior service manager "
            "has been alerted and will call you shortly to resolve this personally."
        )
    elif candidate.intent == "cancel":
        next_label = "Update Schedule Manually"
        next_summary = "Customer requested cancellation. Automated tool server cannot cancel prior bookings directly."
        raw_draft = (
            "We have noted your cancellation request. Our service desk will update your "
            "appointment record and confirm shortly."
        )
    elif booking_eligible_intent and not has_concrete_slot:
        next_label = "Confirm Preferred Time"
        next_summary = "Customer wants a service slot, but date or time window is still missing."
        raw_draft = (
            "Please confirm which date and time window (morning, afternoon, or evening) works best for you "
            "so we can lock in your appointment."
        )
    elif needs_human:
        next_label = "Needs Advisor Check"
        next_summary = "Customer or vehicle identity needs manual verification before taking action."
        raw_draft = "Thank you for reaching out. Our advisor is reviewing your vehicle details and will respond shortly."
    else:
        next_label = "Review & Send Reply"
        next_summary = f"Ready for advisor confirmation ({candidate.intent.replace('_', ' ')})."
        raw_draft = candidate.proposed_reply_draft

    if sales_paused:
        # Enforce strict anger suppression in customer-facing reply
        raw_draft = raw_draft.split("Additionally")[0].strip()

    safe_draft, _ = sanitize_reply_draft(raw_draft)

    return PolicyDecision(
        customer_id=identity.customer_id,
        vehicle=vehicle,
        urgency=urgency,
        escalation=EscalationInfo(escalate=esc_escalate, reason=esc_reason),
        sales_lead=sales_lead,
        injection_detected=injection_detected,
        needs_human=needs_human,
        authorize_slot_check=authorize_slot_check,
        authorize_booking=authorize_booking,
        initial_booking_status=initial_booking_status,
        evidence_spans=lead_spans,
        crm_snapshot=crm_snapshot,
        next_step_label=next_label,
        next_step_summary=next_summary,
        reply_draft=safe_draft,
        sales_follow_up_paused=sales_paused,
    )


def finalize_booking_state(
    *,
    booking_status: str,
    slot_id: str | None,
    ticket_id: str | None,
    execution_outcome: ExecutionOutcome,
    policy: PolicyDecision,
) -> tuple[BookingInfo, bool, str, str]:
    """Assemble final BookingInfo and updated Next Step labels after mock-tools execution."""
    final_needs_human = policy.needs_human
    next_label = policy.next_step_label
    next_summary = policy.next_step_summary

    if execution_outcome == "unresolved_503":
        final_needs_human = True
        next_label = "Tool Server Unreachable — Verify Manually"
        next_summary = (
            "mock-tools failed repeatedly (execution outcome unconfirmed). "
            "Check CRM before creating a ticket manually."
        )
    elif execution_outcome == "rejected_409":
        next_label = "Slot Full — Ask Customer for Another Time"
        next_summary = (
            "Requested slot filled during booking. Ticket saved as awaiting_customer; "
            "do not book an unrequested slot."
        )
    elif booking_status == "booked" and slot_id:
        next_label = "Booked — Share Confirmation"
        next_summary = f"Confirmed slot {slot_id} and created ticket {ticket_id}."

    booking = BookingInfo(
        status=booking_status,  # type: ignore[arg-type]
        slot_id=slot_id,
        ticket_id=ticket_id,
    )
    return booking, final_needs_human, next_label, next_summary
