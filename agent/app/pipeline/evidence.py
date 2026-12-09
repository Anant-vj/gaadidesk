"""Verbatim evidence reconstruction and provenance metadata builder.

Always traces quotes back to immutable original customer messages and prevents
masked placeholders, dealer text, or LLM paraphrases from entering sales_lead.evidence.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict

from app.pipeline.preprocess import PreprocessedThread, ProcessedMessage
from app.schemas.internal import EvidenceSpan

MASK_PLACEHOLDER_RE = re.compile(
    r"\[(?:PHONE_\d+|REDACTED_[A-Z]+)\]|&lt;|&gt;|\[user-text:[A-Z]+\]"
)


class VerifiedQuote(BaseModel):
    """Exact original customer substring verified against immutable thread messages."""

    model_config = ConfigDict(extra="forbid")

    message_id: str
    start_char: int
    end_char: int
    quote: str


def _find_in_message(
    pmsg: ProcessedMessage, candidate: str
) -> VerifiedQuote | None:
    """Locate candidate verbatim inside original text, or remap from normalized text."""
    orig = pmsg.original.text
    if not candidate or MASK_PLACEHOLDER_RE.search(candidate):
        return None

    # 1. Exact substring match in immutable original text
    exact_idx = orig.find(candidate)
    if exact_idx != -1:
        return VerifiedQuote(
            message_id=pmsg.original.id,
            start_char=exact_idx,
            end_char=exact_idx + len(candidate),
            quote=orig[exact_idx : exact_idx + len(candidate)],
        )

    # 2. Match against normalized text and project back to original char offsets
    norm = pmsg.normalized_text
    norm_idx = norm.find(candidate)
    if norm_idx == -1:
        norm_idx = norm.lower().find(candidate.lower())
    if norm_idx != -1 and pmsg.norm_to_orig_indices:
        end_norm_idx = norm_idx + len(candidate) - 1
        if 0 <= norm_idx < len(pmsg.norm_to_orig_indices) and 0 <= end_norm_idx < len(
            pmsg.norm_to_orig_indices
        ):
            orig_start = pmsg.norm_to_orig_indices[norm_idx]
            orig_end = pmsg.norm_to_orig_indices[end_norm_idx] + 1
            sliced = orig[orig_start:orig_end]
            if sliced.strip():
                return VerifiedQuote(
                    message_id=pmsg.original.id,
                    start_char=orig_start,
                    end_char=orig_end,
                    quote=sliced,
                )

    return None


def reconstruct_customer_evidence(
    candidates: list[str],
    preprocessed: PreprocessedThread,
) -> tuple[list[str], list[EvidenceSpan]]:
    """Return strictly verified verbatim original customer quotes and cockpit spans."""
    verified_quotes: list[str] = []
    spans: list[EvidenceSpan] = []
    customer_msgs = [m for m in preprocessed.messages if m.original.sender == "customer"]

    for cand in candidates:
        cleaned = cand.strip()
        if not cleaned or MASK_PLACEHOLDER_RE.search(cleaned):
            continue
        matched: VerifiedQuote | None = None
        for pmsg in customer_msgs:
            matched = _find_in_message(pmsg, cleaned)
            if matched is not None:
                break
        if matched is None:
            continue
        if matched.quote not in verified_quotes:
            verified_quotes.append(matched.quote)
        spans.append(
            EvidenceSpan(
                field_name="sales_lead",
                message_id=matched.message_id,
                start_char=matched.start_char,
                end_char=matched.end_char,
                quote=matched.quote,
                source_type="customer_quote",
                explanation="Customer buying interest quote verified in original message.",
            )
        )

    return verified_quotes, spans


def make_field_span(
    *,
    field_name: str,
    candidate_quote: str,
    preprocessed: PreprocessedThread,
    explanation: str = "",
) -> EvidenceSpan | None:
    """Build a single grounded EvidenceSpan from an original customer message if matched."""
    for pmsg in preprocessed.messages:
        if pmsg.original.sender != "customer":
            continue
        found = _find_in_message(pmsg, candidate_quote)
        if found is not None:
            return EvidenceSpan(
                field_name=field_name,
                message_id=found.message_id,
                start_char=found.start_char,
                end_char=found.end_char,
                quote=found.quote,
                source_type="customer_quote",
                explanation=explanation,
            )
    return None
