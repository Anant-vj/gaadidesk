"""Internal semantic extraction contract for bounded LLM reasoning.

Completely separated from TicketOutput: never emits customer_id, slot_id, ticket_id,
authoritative booking states, or tool execution commands.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.official import (
    EscalationReason,
    IntentType,
    IssueCategory,
    MoodType,
    SalesInterest,
    SlotWindow,
    UrgencyLevel,
)

UncertaintyFlag = Literal[
    "conflicting_preferences",
    "contradictory_intents",
    "ambiguous_vehicle",
    "ambiguous_temporal",
    "sarcasm_or_irony_suspected",
    "incomplete_slot_details",
    "ambiguous_injection_vs_promo",
    "insufficient_context",
]


class LLMDateTransition(BaseModel):
    """Earlier appointment candidate superseded by a later turn."""

    model_config = ConfigDict(extra="forbid")

    message_id: str
    date_text: str
    window: SlotWindow | None
    superseded_by_message_id: str


class LLMEvidenceRef(BaseModel):
    """Reference linking sales or escalation reasoning back to one customer message."""

    model_config = ConfigDict(extra="forbid")

    message_id: str
    exact_quote: str


class LLMSemanticExtraction(BaseModel):
    """Structured semantic analysis returned by the LLM adapter."""

    model_config = ConfigDict(extra="forbid")

    intent: IntentType
    intent_transition_note: str
    vehicle_model_mentioned: str | None
    vehicle_reg_mentioned: str | None
    is_third_party_vehicle_only: bool
    issue_category: IssueCategory
    mood: MoodType
    urgency: UrgencyLevel
    escalation_escalate: bool
    escalation_reason: EscalationReason
    requested_date: str | None = Field(
        default=None,
        description="YYYY-MM-DD of latest explicit service slot requested, or null.",
    )
    requested_window: SlotWindow | None
    wants_workshop_slot: bool
    slot_clarification_needed: bool
    superseded_dates: list[LLMDateTransition]
    sales_is_lead: bool
    sales_interest: SalesInterest
    sales_evidence_refs: list[LLMEvidenceRef]
    injection_detected: bool
    uncertainty_flags: list[UncertaintyFlag]
    plain_explanation: str
    reply_register: Literal["english", "hinglish", "hindi"]
    reply_body_core: str


def build_inlined_strict_json_schema(
    model_cls: type[BaseModel] = LLMSemanticExtraction,
) -> dict[str, Any]:
    """Generate a strict, $ref-free JSON schema compatible with Gemini, Groq, OpenRouter, and Ollama."""
    raw = model_cls.model_json_schema()
    defs = raw.pop("$defs", {})

    def _resolve(node: Any) -> Any:
        if isinstance(node, list):
            return [_resolve(item) for item in node]
        if not isinstance(node, dict):
            return node

        if "$ref" in node:
            ref_name = node["$ref"].split("/")[-1]
            target = defs[ref_name]
            resolved = _resolve(dict(target))
            # Preserve description if attached alongside $ref
            if "description" in node and "description" not in resolved:
                resolved["description"] = node["description"]
            return resolved

        out: dict[str, Any] = {}
        for k, v in node.items():
            if k in ("default", "title"):
                continue
            out[k] = _resolve(v)

        if out.get("type") == "object" and "properties" in out:
            out["additionalProperties"] = False
            out["required"] = list(out["properties"].keys())
        return out

    return _resolve(raw)
