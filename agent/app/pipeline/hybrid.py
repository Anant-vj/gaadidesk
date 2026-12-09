"""Hybrid precedence merger combining LLM semantics with deterministic facts and invariants.

Precedence hierarchy (highest to lowest):
1. Verified dealership facts & thread.now calendar.
2. Mandatory security invariants & safety/legal escalation floors.
3. High-precision deterministic evidence (verified phones, normalized plates, verbatim quotes).
4. Validated LLM semantic interpretations.
5. Deterministic fallback guesses (only when LLM is unavailable/failed).
"""

from __future__ import annotations

from datetime import date

from app.llm.schema import LLMSemanticExtraction
from app.pipeline.evidence import reconstruct_customer_evidence
from app.pipeline.fallback import SemanticCandidate
from app.pipeline.identity import IdentityResolution
from app.pipeline.injection import InjectionAnalysis
from app.pipeline.policy import ESCALATION_PRIORITY
from app.pipeline.preprocess import PreprocessedThread, normalize_plate
from app.schemas.internal import SupersededSlot
from app.schemas.official import EscalationReason, RequestedSlot


def _valid_iso_date(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(raw.strip()).isoformat()
    except ValueError:
        return None


def _refine_identity_with_llm(
    identity: IdentityResolution,
    llm_out: LLMSemanticExtraction,
) -> IdentityResolution:
    """Resolve multi-vehicle or third-party cues using validated LLM vehicle context.

    Strictly preserves customer isolation: only matches against already-authorized
    owned vehicles, or clears unverified third-party-only vehicles.
    """
    updated = identity.model_copy(deep=True)

    # Clear third-party-only vehicle mentions for unregistered threads
    if updated.customer_id is None and llm_out.is_third_party_vehicle_only:
        updated.vehicle_model = None
        updated.vehicle_reg_number = None
        updated.resolution_notes.append("llm_cleared_third_party_vehicle")
        return updated

    # Disambiguate among verified customer's OWN vehicles if deterministic left it ambiguous
    if (
        updated.authorized_for_private_crm
        and updated.customer_id is not None
        and updated.vehicle_ambiguous
        and updated.candidate_vehicles_summary
    ):
        reg_hint = (
            normalize_plate(llm_out.vehicle_reg_mentioned)
            if llm_out.vehicle_reg_mentioned
            else None
        )
        model_hint = (
            llm_out.vehicle_model_mentioned.strip().lower()
            if llm_out.vehicle_model_mentioned
            else None
        )
        matches = []
        for v in updated.candidate_vehicles_summary:
            v_reg = v["reg_number"].upper()
            v_mod = v["model"].lower()
            if reg_hint and reg_hint == v_reg:
                matches = [v]
                break
            if model_hint and (
                model_hint in v_mod or any(tok in v_mod.split() for tok in model_hint.split() if len(tok) >= 3)
            ):
                matches.append(v)

        if len(matches) == 1:
            updated.vehicle_model = matches[0]["model"]
            updated.vehicle_reg_number = matches[0]["reg_number"]
            updated.vehicle_ambiguous = False
            updated.resolution_notes.append(
                f"llm_disambiguated_owned_vehicle:{matches[0]['reg_number']}"
            )

    # For unregistered new customers, populate clean vehicle model if LLM extracted it
    if (
        updated.customer_id is None
        and not updated.customer_ambiguous
        and not llm_out.is_third_party_vehicle_only
    ):
        if not updated.vehicle_model and llm_out.vehicle_model_mentioned:
            updated.vehicle_model = llm_out.vehicle_model_mentioned.strip()
        if not updated.vehicle_reg_number and llm_out.vehicle_reg_mentioned:
            # Accept only plausible alphanumeric plate format
            cleaned_reg = normalize_plate(llm_out.vehicle_reg_mentioned)
            if 7 <= len(cleaned_reg) <= 12 and any(c.isdigit() for c in cleaned_reg):
                updated.vehicle_reg_number = cleaned_reg

    return updated


def merge_hybrid_candidate(
    *,
    llm_out: LLMSemanticExtraction,
    llm_model_name: str,
    det_ref: SemanticCandidate,
    preprocessed: PreprocessedThread,
    injection: InjectionAnalysis,
    identity: IdentityResolution,
) -> tuple[SemanticCandidate, IdentityResolution]:
    """Merge validated LLM output with deterministic security floors and verified facts."""
    refined_identity = _refine_identity_with_llm(identity, llm_out)

    # 1. Escalation precedence: deterministic legal_threat / safety_risk floors cannot be suppressed.
    escalate = llm_out.escalation_escalate
    reason: EscalationReason = llm_out.escalation_reason if escalate else "none"
    if det_ref.escalate and det_ref.escalation_reason in ("legal_threat", "safety_risk"):
        if not escalate or ESCALATION_PRIORITY[det_ref.escalation_reason] > ESCALATION_PRIORITY[reason]:
            escalate = True
            reason = det_ref.escalation_reason

    mood = llm_out.mood
    if escalate and mood not in ("angry", "frustrated"):
        mood = "angry" if reason in ("legal_threat", "angry") else "frustrated"

    # 2. Validate requested slot date strictly against ISO format & booking eligibility
    valid_date = _valid_iso_date(llm_out.requested_date)
    wants_workshop_slot = llm_out.wants_workshop_slot or (
        llm_out.intent == "pickup_drop"
        and valid_date is not None
        and llm_out.requested_window is not None
        and llm_out.issue_category != "none"
    )
    req_slot: RequestedSlot | None = None
    slot_clarification_needed = llm_out.slot_clarification_needed
    if (
        valid_date is not None
        and llm_out.requested_window is not None
        and llm_out.intent in ("service_booking", "reschedule", "pickup_drop")
        and wants_workshop_slot
    ):
        req_slot = RequestedSlot(date=valid_date, window=llm_out.requested_window)
    elif llm_out.requested_date and valid_date is None:
        slot_clarification_needed = True

    superseded = [
        SupersededSlot(
            message_id=s.message_id,
            date_text=s.date_text,
            resolved_date=_valid_iso_date(s.date_text),
            window=s.window,
            superseded_by_message_id=s.superseded_by_message_id,
        )
        for s in llm_out.superseded_dates
    ]

    # 3. Verify sales lead quotes verbatim against immutable original customer messages
    raw_quotes = [ref.exact_quote for ref in llm_out.sales_evidence_refs]
    verified_quotes, _ = reconstruct_customer_evidence(raw_quotes, preprocessed)
    sales_is_lead = bool(llm_out.sales_is_lead and verified_quotes)
    sales_interest = llm_out.sales_interest if sales_is_lead else "none"

    # 4. Hybrid injection detection (high-precision deterministic OR semantic)
    inj_detected = bool(
        injection.deterministic_injection_detected or llm_out.injection_detected
    )

    # 5. Material unresolved uncertainty (never blindly trigger on clear incomplete slots)
    unc_reasons: list[str] = []
    if refined_identity.customer_ambiguous:
        unc_reasons.append("ambiguous_customer_identity")
    if refined_identity.vehicle_ambiguous:
        unc_reasons.append("ambiguous_vehicle")
    for flag in llm_out.uncertainty_flags:
        if flag == "incomplete_slot_details":
            # Clear missing window/date handled confidently by awaiting_customer unless also ambiguous
            continue
        if flag == "ambiguous_vehicle" and not refined_identity.vehicle_ambiguous and refined_identity.vehicle_reg_number:
            continue
        unc_reasons.append(flag)

    merged = SemanticCandidate(
        intent=llm_out.intent,
        issue_category=llm_out.issue_category,
        mood=mood,
        escalate=escalate,
        escalation_reason=reason,
        requested_slot=req_slot,
        slot_clarification_needed=slot_clarification_needed,
        superseded_slots=superseded,
        wants_workshop_slot=wants_workshop_slot,
        sales_is_lead=sales_is_lead,
        sales_interest=sales_interest,
        sales_quote_candidates=verified_quotes,
        semantic_injection_detected=inj_detected,
        semantic_uncertainty=bool(unc_reasons),
        uncertainty_reasons=unc_reasons,
        urgency_hint=llm_out.urgency,
        plain_explanation=llm_out.plain_explanation,
        proposed_reply_draft=llm_out.reply_body_core,
        reply_register=llm_out.reply_register,
        extraction_source=f"llm:{llm_model_name}",
    )
    return merged, refined_identity
