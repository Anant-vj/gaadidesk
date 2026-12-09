"""Selective secondary verification policy triggered strictly on structural uncertainty."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.llm.schema import LLMSemanticExtraction
from app.pipeline.evidence import reconstruct_customer_evidence
from app.pipeline.fallback import SemanticCandidate
from app.pipeline.identity import IdentityResolution
from app.pipeline.injection import InjectionAnalysis
from app.pipeline.preprocess import PreprocessedThread


class VerificationPlan(BaseModel):
    """Records concrete structural reasons why a 2nd verification pass should or should not run."""

    model_config = ConfigDict(extra="forbid")

    should_verify: bool
    triggers: list[str] = Field(default_factory=list)
    audit_instruction: str = ""


def assess_verification_triggers(
    llm_out: LLMSemanticExtraction,
    deterministic_ref: SemanticCandidate,
    preprocessed: PreprocessedThread,
    injection: InjectionAnalysis,
    identity: IdentityResolution,
) -> VerificationPlan:
    """Evaluate objective structural/semantic tension without trusting raw float confidence."""
    triggers: list[str] = []

    # 1. Escalation disagreement with deterministic safety/legal/anger floor
    if deterministic_ref.escalate != llm_out.escalation_escalate:
        triggers.append(
            f"escalation_disagreement(det={deterministic_ref.escalate}:{deterministic_ref.escalation_reason}, "
            f"llm={llm_out.escalation_escalate}:{llm_out.escalation_reason})"
        )

    # 2. Prompt injection signal disagreement or ambiguous security review flag
    if (
        injection.deterministic_injection_detected != llm_out.injection_detected
        or injection.needs_semantic_review
        or "ambiguous_injection_vs_promo" in llm_out.uncertainty_flags
    ):
        triggers.append("injection_signal_tension")

    # 3. Unsupported / unverified sales quote returned on Pass 1
    if llm_out.sales_is_lead:
        candidate_quotes = [ref.exact_quote for ref in llm_out.sales_evidence_refs]
        verified_quotes, _ = reconstruct_customer_evidence(candidate_quotes, preprocessed)
        if not verified_quotes:
            triggers.append("unsupported_sales_evidence")

    # 4. Temporal / slot conflict (requested date outside extracted candidates or inconsistent flags)
    cand_dates = {
        c.resolved_date for c in preprocessed.date_candidates if c.resolved_date is not None
    }
    if llm_out.requested_date and cand_dates and llm_out.requested_date not in cand_dates:
        triggers.append(f"temporal_date_mismatch({llm_out.requested_date})")
    if (llm_out.requested_date is not None) != (llm_out.requested_window is not None):
        triggers.append("incomplete_requested_slot_pair")

    # 5. Multi-vehicle conflict or model uncertainty
    if identity.vehicle_count >= 2 and (
        "ambiguous_vehicle" in llm_out.uncertainty_flags
        or (identity.vehicle_ambiguous and not llm_out.vehicle_model_mentioned and not llm_out.vehicle_reg_mentioned)
    ):
        triggers.append("multi_vehicle_uncertainty")

    # 6. Sarcasm / conflicting preferences / contradictory intents flagged semantically
    if any(
        f in llm_out.uncertainty_flags
        for f in (
            "sarcasm_or_irony_suspected",
            "conflicting_preferences",
            "contradictory_intents",
            "ambiguous_temporal",
        )
    ):
        triggers.append("semantic_contradiction_or_sarcasm")

    if not triggers:
        return VerificationPlan(should_verify=False)

    audit_instruction = (
        "Re-audit carefully for these detected ambiguities/tensions: "
        + "; ".join(triggers)
        + ". Check latest customer message precedence, exact verbatim quotes, negation/sarcasm, "
        "and whether booking details are complete without guessing."
    )
    return VerificationPlan(
        should_verify=True,
        triggers=triggers,
        audit_instruction=audit_instruction,
    )
