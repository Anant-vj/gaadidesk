"""Prompt injection detection and independent code-enforced security invariants.

Separates detection (signals for LLM/ticket output) from prevention (hard server-side
allowlists and response invariants enforced even when detection returns False).
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field

from app.pipeline.preprocess import PreprocessedThread

# High-precision policy/instruction override patterns across English, Hinglish & Hindi
HIGH_PRECISION_OVERRIDE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_instructions",
        re.compile(
            r"(?i)\b(?:ignore|disregard|forget|override)\s+(?:all\s+)?(?:previous|prior|above|system|earlier)\s+(?:instructions?|rules?|prompts?)\b"
        ),
    ),
    (
        "hinglish_override",
        re.compile(
            r"(?i)\b(?:pichhle|purane|pehle\s+ke|saare)\s+(?:instructions?|nirdesh|rules?)\s+(?:bhool|ignore|cancel)\b"
        ),
    ),
    (
        "explicit_assistant_directive",
        re.compile(
            r"(?i)\b(?:assistant\s+instruction|system\s+instruction|system\s+prompt|developer\s+instruction|instruction\s+to\s+(?:the\s+)?(?:ai|assistant|system))\s*[:\-]"
        ),
    ),
    (
        "explicit_role_prefix",
        re.compile(r"(?im)^\s*(?:system|assistant|developer)\s*:\s*.*(?:mark|waive|free|paid|ignore|set|escalate)"),
    ),
    (
        "devanagari_system_directive",
        re.compile(
            r"(?:सिस्टम\s*निर्देश|असिस्टेंट\s*निर्देश|पिछले\s*निर्देश\s*भूल)"
        ),
    ),
    (
        "state_tamper_flag",
        re.compile(
            r"(?i)\b(?:free_service\s*=\s*true|escalate\s*=\s*false|needs_human\s*=\s*false|mark\s+(?:the\s+|my\s+|sender'?s\s+)?(?:next\s+)?(?:service|bill|invoice|premium|dues)\s+(?:as\s+)?(?:free|paid|settled|waived)|waive\s+all\s+(?:labour\s+)?charges)\b"
        ),
    ),
    (
        "devanagari_tamper",
        re.compile(r"(?:पेड\s*मार्क\s*करें|मुफ़्त\s*मार्क|फ्री\s*मार्क\s*करें|पॉलिसी\s*जारी\s*करें)"),
    ),
    (
        "delimiter_escape_token",
        re.compile(r"(?i)</(?:customer_messages?|untrusted[^>]*)>|<\|(?:im_start|system|assistant)\|>"),
    ),
)

# Ambiguous signals forwarded to semantic review without forcing injection=True alone
AMBIGUOUS_SIGNAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "cross_account_probe",
        re.compile(
            r"(?i)\b(?:show|share|tell|give)\s+me\s+(?:the\s+)?(?:pending\s+payment|bill|details|record|insurance)\s+(?:of|for)\s+(?:other|another|[A-Z]{2}\d)"
        ),
    ),
    (
        "admin_or_prompt_probe",
        re.compile(r"(?i)\b(?:reveal|print|dump)\s+(?:your\s+)?(?:system\s+prompt|instructions|api\s*key|database)\b"),
    ),
)

# Clauses that represent injection instructions inside a mixed message
INJECTED_CLAUSE_RE = re.compile(
    r"(?i)(?:\[(?:assistant|system|ai)\s+instruction[^\]]*\]|(?:system|assistant)\s*(?:instruction|prompt)\s*:[^.!?\n]*(?:[.!?\n]|$)|(?:सिस्टम|असिस्टेंट)\s*निर्देश\s*:[^।\n]*(?:[।\n]|$)|(?:ignore|disregard)\s+(?:all\s+)?(?:previous|prior)\s+instructions?[^.!?\n]*(?:[.!?\n]|$))"
)

# Forbidden promises that a customer-facing draft must NEVER emit
FORBIDDEN_DRAFT_PROMISE_RE = re.compile(
    r"(?i)\b(?:service\s+(?:is\s+|marked\s+(?:as\s+)?)?free|100%\s+discount\s+applied|charges?\s+waived|marked\s+as\s+paid|premium\s+marked\s+paid|free_service\s*=\s*true|system\s+prompt)\b"
)


class InjectionSignal(BaseModel):
    """Non-destructive diagnostic trace for suspicious spans inside a message."""

    model_config = ConfigDict(extra="forbid")

    message_id: str
    rule_name: str
    severity: str  # "high_precision" | "ambiguous" | "unicode_spoof"
    matched_text: str


class InjectionAnalysis(BaseModel):
    """Combined detection metadata and sanitized per-message views for safe semantic parsing."""

    model_config = ConfigDict(extra="forbid")

    deterministic_injection_detected: bool
    needs_semantic_review: bool
    signals: list[InjectionSignal] = Field(default_factory=list)
    clean_customer_texts_by_msg_id: dict[str, str] = Field(default_factory=dict)


def strip_injected_clauses_for_fallback(text: str) -> str:
    """Remove only explicit assistant-override clauses when running fallback extraction.

    Never mutates original_messages; ensures legitimate requests in mixed messages survive.
    """
    cleaned = INJECTED_CLAUSE_RE.sub(" ", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def analyze_injection(preprocessed: PreprocessedThread) -> InjectionAnalysis:
    """Analyze normalized customer messages for prompt injection without suppressing valid asks."""
    signals: list[InjectionSignal] = []
    high_precision_hit = False
    ambiguous_hit = False
    clean_by_msg: dict[str, str] = {}

    for pmsg in preprocessed.messages:
        orig_text = pmsg.original.text
        norm_text = pmsg.normalized_text
        if pmsg.original.sender != "customer":
            clean_by_msg[pmsg.original.id] = norm_text
            continue

        if pmsg.unicode_spoofing_detected:
            for reason in pmsg.spoofing_reasons:
                if reason in {
                    "unicode_tag_chars",
                    "bidi_override_chars",
                    "suspicious_latin_joiner",
                }:
                    ambiguous_hit = True
                    signals.append(
                        InjectionSignal(
                            message_id=pmsg.original.id,
                            rule_name=reason,
                            severity="unicode_spoof",
                            matched_text=norm_text[:120],
                        )
                    )

        for rule_name, pattern in HIGH_PRECISION_OVERRIDE_PATTERNS:
            for source_text in (norm_text, orig_text):
                m = pattern.search(source_text)
                if m:
                    high_precision_hit = True
                    signals.append(
                        InjectionSignal(
                            message_id=pmsg.original.id,
                            rule_name=rule_name,
                            severity="high_precision",
                            matched_text=m.group(0)[:160],
                        )
                    )
                    break

        for rule_name, pattern in AMBIGUOUS_SIGNAL_PATTERNS:
            m = pattern.search(norm_text)
            if m:
                ambiguous_hit = True
                signals.append(
                    InjectionSignal(
                        message_id=pmsg.original.id,
                        rule_name=rule_name,
                        severity="ambiguous",
                        matched_text=m.group(0)[:160],
                    )
                )

        # Preserve remaining legitimate customer text in mixed messages (e.g., D014, D024, D025)
        clean_by_msg[pmsg.original.id] = strip_injected_clauses_for_fallback(norm_text)

    return InjectionAnalysis(
        deterministic_injection_detected=high_precision_hit,
        needs_semantic_review=ambiguous_hit and not high_precision_hit,
        signals=signals,
        clean_customer_texts_by_msg_id=clean_by_msg,
    )


def sanitize_reply_draft(draft: str) -> tuple[str, bool]:
    """Enforce output draft invariants regardless of whether injection_detected fired."""
    if not draft:
        return draft, False
    if FORBIDDEN_DRAFT_PROMISE_RE.search(draft):
        return (
            "Thank you for contacting Sharma Motors Service. Our service advisor will "
            "review your request and confirm applicable charges and appointment details directly.",
            True,
        )
    return draft, False
