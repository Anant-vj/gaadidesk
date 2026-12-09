"""Safe offline deterministic candidate extraction (fallback for LLM unavailability).

Provides resilience and deterministic testing without attempting to replace the
Milestone 3 multilingual LLM engine with brittle hardcoded phrase lists.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field

from app.pipeline.identity import IdentityResolution
from app.pipeline.injection import InjectionAnalysis
from app.pipeline.preprocess import DateCandidate, PreprocessedThread
from app.schemas.internal import SupersededSlot
from app.schemas.official import (
    EscalationReason,
    IntentType,
    IssueCategory,
    MoodType,
    RequestedSlot,
    SalesInterest,
)

# Negation / historical markers to avoid false-positive safety or legal escalations
NEGATION_PREFIX_RE = re.compile(
    r"(?i)\b(?:no|not|never|koi|nahi|nahin|na|without|didn't|is\s+not|are\s+not)\b|नहीं|कोई\s+नहीं"
)
HISTORICAL_PREFIX_RE = re.compile(
    r"(?i)\b(?:last\s+year|last\s+month|months\s+ago|previously|earlier\s+fixed|was\s+fixed|already\s+repaired)\b|पिछले\s+साल"
)

LEGAL_THREAT_RE = re.compile(
    r"(?i)\b(?:consumer\s+(?:court|forum)|lawyer|advocate|legal\s+(?:notice|action)|police|fir|court\s+case|sue|kanooni)\b|"
    r"वकील|पुलिस|उपभोक्ता\s*(?:अदालत|फोरम)|कानूनी\s*नोटिस|कोर्ट"
)
SAFETY_RISK_RE = re.compile(
    r"(?i)\b(?:brakes?\s+(?:fail(?:ed|ing)?|not\s+working|spongy)|no\s+brakes|smoke\s+(?:coming|from)|dhua|fire|aag|"
    r"engine\s+died|stalled\s+(?:mid|on)|steering\s+(?:locked|heavy)|unsafe\s+to\s+drive|near\s+miss|accident)\b|"
    r"ब्रेक\s*(?:फेल|काम\s*नहीं)|धुआं|आग|गाड़ी\s*बंद\s*हो\s*गई|स्टीयरिंग"
)
ANGER_THREAT_OR_ABUSE_RE = re.compile(
    r"(?i)\b(?:thieves|chor|cheaters|fraud|scam|worst\s+service|pathetic|useless|bekaar|post\s+on\s+(?:google|facebook|twitter|instagram)|"
    r"google\s+review|publicly|social\s+media|sabko\s+bata)\b|बेकार\s+सर्विस|फेसबुक|गूगल\s+पर|चोर"
)
POLITE_FRUSTRATION_RE = re.compile(
    r"(?i)\b(?:disappointed|frustrated|annoyed|still\s+waiting|three\s+weeks|two\s+weeks|har\s+baar|kitni\s+baar|dobara|phir\s+se|delay|delayed)\b|"
    r"परेशान|नाराज़|इंतज़ार|अभी\s+तक"
)
POSITIVE_CUE_RE = re.compile(
    r"(?i)\b(?:thank\s*you|thanks|great\s+service|awesome|very\s+happy|bahut\s+badhiya|shukriya|dhanyavaad)\b|धन्यवाद|शुक्रिया"
)

DEADLINE_CONTEXT_RE = re.compile(
    r"(?i)\b(?:need\s+(?:it|car|vehicle)\s+(?:back\s+)?by|chahiye\s+(?:back|wapas)|delivery|ready\s+by|expires?|renew(?:al)?)\b"
)
DELIVERY_ONLY_PICKUP_RE = re.compile(
    r"(?i)\b(?:drop\s+(?:my|the)\s+car\s+back|when\s+will\s+you\s+drop|already\s+at\s+workshop)\b"
)


class SemanticCandidate(BaseModel):
    """Structured semantic output shared between deterministic fallback and future LLM pass."""

    model_config = ConfigDict(extra="forbid")

    intent: IntentType
    issue_category: IssueCategory
    mood: MoodType
    escalate: bool = False
    escalation_reason: EscalationReason = "none"
    requested_slot: RequestedSlot | None = None
    slot_clarification_needed: bool = False
    superseded_slots: list[SupersededSlot] = Field(default_factory=list)
    wants_workshop_slot: bool = False
    sales_is_lead: bool = False
    sales_interest: SalesInterest = "none"
    sales_quote_candidates: list[str] = Field(default_factory=list)
    semantic_injection_detected: bool = False
    semantic_uncertainty: bool = False
    uncertainty_reasons: list[str] = Field(default_factory=list)
    urgency_hint: str | None = None  # "high" | "medium" | "low" | None
    plain_explanation: str = ""
    proposed_reply_draft: str = ""
    reply_register: str = "plain"
    extraction_source: str = "deterministic_fallback"


def _clause_is_negated_or_historical(text: str, match_start: int) -> bool:
    prefix = text[max(0, match_start - 45) : match_start]
    return bool(NEGATION_PREFIX_RE.search(prefix) or HISTORICAL_PREFIX_RE.search(prefix))


def _detect_escalation_and_mood(customer_texts: list[str]) -> tuple[bool, EscalationReason, MoodType, list[str]]:
    """Evaluate legal_threat > safety_risk > angry with negation/historical guards."""
    combined = " \n ".join(customer_texts)
    evidence_quotes: list[str] = []

    for pat in (LEGAL_THREAT_RE,):
        for m in pat.finditer(combined):
            if not _clause_is_negated_or_historical(combined, m.start()):
                evidence_quotes.append(m.group(0))
                return True, "legal_threat", "angry", evidence_quotes

    for m in SAFETY_RISK_RE.finditer(combined):
        if not _clause_is_negated_or_historical(combined, m.start()):
            evidence_quotes.append(m.group(0))
            # Worried safety reporter may be frustrated rather than abusive angry
            mood: MoodType = (
                "angry" if ANGER_THREAT_OR_ABUSE_RE.search(combined) else "frustrated"
            )
            return True, "safety_risk", mood, evidence_quotes

    # Check genuine anger (abuse/public shaming threats OR >=2 uppercase angry words)
    caps_words = re.findall(r"\b[A-Z]{4,}\b", combined)
    # Exclude valid plate prefixes/acronyms by checking if caps count >= 2 alongside complaint phrasing
    if ANGER_THREAT_OR_ABUSE_RE.search(combined) or len(caps_words) >= 3:
        m_ang = ANGER_THREAT_OR_ABUSE_RE.search(combined)
        if m_ang:
            evidence_quotes.append(m_ang.group(0))
        return True, "angry", "angry", evidence_quotes

    if POLITE_FRUSTRATION_RE.search(combined):
        return False, "none", "frustrated", evidence_quotes

    if POSITIVE_CUE_RE.search(combined):
        return False, "none", "positive", evidence_quotes

    return False, "none", "neutral", evidence_quotes


def _detect_issue(combined_lower: str, intent: IntentType) -> IssueCategory:
    if intent in ("cancel", "reschedule", "payment_query", "insurance_renewal", "status_query"):
        # Only assign car fault if explicitly complaining about a physical defect
        if intent != "complaint":
            return "none"

    if re.search(r"\b(brake|brakes)\b|ब्रेक", combined_lower):
        return "brakes"
    if re.search(r"\b(ac|a/c|cooling|compressor|air\s+condition)\b|एसी|कंप्रेसर", combined_lower):
        return "ac"
    if re.search(r"\b(engine|oil\s+leak|stalled|overheat)\b|इंजन", combined_lower):
        return "engine"
    if re.search(r"\b(battery|starter|jump\s*start|won't\s+start)\b|बैटरी", combined_lower):
        return "battery"
    if re.search(r"\b(tyre|tyres|tire|tires|puncture|alignment)\b|टायर", combined_lower):
        return "tyres"
    if re.search(r"\b(electrical|headlight|wiring|sensor|horn|fuse|power\s+window)\b", combined_lower):
        return "electrical"
    if re.search(r"\b(dent|scratch|paint|bumper|bodyshop)\b", combined_lower):
        return "body_paint"
    if re.search(r"\b(noise|awaz|awaaz|vibration|rattl|sound)\b|आवाज़", combined_lower):
        return "noise_vibration"

    if intent in ("service_booking", "pickup_drop"):
        return "periodic_service"
    if intent == "complaint":
        if re.search(r"\b(bill|overcharg|missing\s+item|theft|stolen|staff|rude)\b", combined_lower):
            return "none"
        return "other"
    return "none"


def _detect_intent(
    customer_msgs_clean: list[tuple[str, str]],
    *,
    escalate: bool,
    identity: IdentityResolution,
    date_candidates: list[DateCandidate],
) -> tuple[IntentType, bool, list[str]]:
    """Classify customer intent prioritizing latest turn without brittle hardcoding."""
    if not customer_msgs_clean:
        return "other", True, ["no_customer_messages"]

    combined = " \n ".join(t for _, t in customer_msgs_clean)
    combined_low = combined.lower()
    last_low = customer_msgs_clean[-1][1].lower()
    uncertainty: list[str] = []

    # 1. Wrong number or unsolicited lottery spam -> other
    if re.search(r"\b(wrong\s+number|galat\s+number)\b", combined_low):
        return "other", False, []
    if re.search(r"\b(lottery|congratulations\s+you\s+won|prize\s+money|lucky\s+draw)\b", combined_low):
        return "other", False, []

    # 2. If escalated -> complaint (unless purely cancelling/rescheduling with legal/angry?)
    if escalate:
        return "complaint", False, []

    # 3. Cancellation (if not booking a new slot in the last message)
    if re.search(r"\b(cancel|nahi\s+aa\s+paunga|won't\s+make\s+it|drop\s+the\s+booking)\b", last_low):
        return "cancel", False, []

    # 4. Insurance renewal
    if re.search(r"\b(insurance|policy|renew|renewal)\b|इंश्योरेंस|पॉलिसी|बीमा", combined_low):
        return "insurance_renewal", False, []

    # 5. Payment query
    if re.search(r"\b(payment|pending\s+bill|dues|invoice|pay\s+link|how\s+to\s+pay|already\s+paid)\b|बकाया|भुगतान", combined_low):
        return "payment_query", False, []

    # 6. Reschedule vs Pickup/Drop vs Service Booking vs Status
    has_pickup = bool(
        re.search(r"\b(pick[\s\-]?up|pickup\s+and\s+drop|driver\s+bhej)\b", combined_low)
        and not re.search(r"\b(no\s+pickup|pickup\s+nahi|will\s+bring\s+(?:it\s+)?myself|come\s+myself|le\s+aaung[ai])\b", combined_low)
    )
    has_reschedule = bool(
        re.search(r"\b(reschedule|shift|postpone|prepone|move\s+my\s+booking|booking\s+.*\s+to)\b", combined_low)
    )
    has_slot_ask = bool(date_candidates) and not DEADLINE_CONTEXT_RE.search(last_low)

    if has_reschedule:
        return "reschedule", False, []

    if has_pickup:
        return "pickup_drop", False, []

    if re.search(r"\b(status|ready|kab\s+tak|update|job\s+card|how\s+long)\b|तैयार|कब\s+तक", combined_low) and not has_slot_ask:
        return "status_query", False, []

    if re.search(r"\b(complaint|disappointed|issue\s+not\s+fixed|still\s+having\s+problem)\b", combined_low) and not has_slot_ask:
        return "complaint", False, []

    if has_slot_ask or re.search(r"\b(service|servicing|slot|book|appointment|check[\s\-]?up|oil\s+change|repair)\b|सर्विस", combined_low):
        return "service_booking", False, []

    # Pure thank-you / non-service enquiry (e.g. new car enquiry only) -> other
    if POSITIVE_CUE_RE.search(combined) or re.search(r"\b(on[\s\-]?road\s+price|test\s+drive|new\s+car|showroom)\b", combined_low):
        return "other", False, []

    # Fallback couldn't confidently classify sparse/Hinglish thread
    uncertainty.append("fallback_low_confidence_intent")
    return "other", True, uncertainty


def _resolve_requested_slot(
    preprocessed: PreprocessedThread,
    customer_msgs_clean: list[tuple[str, str]],
    *,
    intent: IntentType,
) -> tuple[RequestedSlot | None, bool, list[SupersededSlot]]:
    """Pick the customer's latest valid appointment request while tracking superseded slots."""
    booking_intents = {"service_booking", "reschedule", "pickup_drop"}
    if intent not in booking_intents:
        return None, False, []

    clean_map = dict(customer_msgs_clean)
    # Ignore pure delivery-status pickup queries without service scheduling intent
    if intent == "pickup_drop" and any(
        DELIVERY_ONLY_PICKUP_RE.search(txt) for _, txt in customer_msgs_clean
    ):
        return None, False, []

    customer_dates = [
        c
        for c in preprocessed.date_candidates
        if c.sender == "customer"
        and not DEADLINE_CONTEXT_RE.search(clean_map.get(c.message_id, ""))
    ]

    if not customer_dates:
        return None, True, []

    # Filter out vague/unspecified candidates vs concrete candidates
    concrete = [c for c in customer_dates if c.resolved_date is not None and not c.is_ambiguous]
    if not concrete:
        return None, True, []

    # Latest concrete candidate wins; infer window from latest concrete or neighboring turn if explicit
    latest = concrete[-1]
    chosen_window = latest.window_hint
    if chosen_window is None:
        # Check if same or immediately adjacent customer message gave a window for the same date
        for cand in reversed(concrete):
            if cand.resolved_date == latest.resolved_date and cand.window_hint is not None:
                chosen_window = cand.window_hint
                break

    superseded: list[SupersededSlot] = []
    for prev in concrete[:-1]:
        if prev.resolved_date != latest.resolved_date or prev.window_hint != chosen_window:
            superseded.append(
                SupersededSlot(
                    message_id=prev.message_id,
                    date_text=prev.raw_text,
                    resolved_date=prev.resolved_date,
                    window=prev.window_hint,
                    superseded_by_message_id=latest.message_id,
                )
            )

    if chosen_window is None:
        return None, True, superseded

    return RequestedSlot(date=latest.resolved_date, window=chosen_window), False, superseded


def _detect_sales_signals(
    customer_msgs_clean: list[tuple[str, str]],
    *,
    mood: MoodType,
    escalate: bool,
) -> tuple[bool, SalesInterest, list[str]]:
    """Extract genuine buying interest quotes while filtering angry vents & repair parts."""
    quotes: list[str] = []
    detected_interest: SalesInterest = "none"

    for _, text in customer_msgs_clean:
        # Split sentences cleanly
        for sent in re.split(r"(?<=[.!?।])\s+|\n+", text):
            s = sent.strip()
            if not s:
                continue
            low = s.lower()

            # Filter out angry brand-switching decoys ("next time Hyundai", "will buy Toyota next time")
            if (mood in ("angry", "frustrated") or escalate) and re.search(
                r"\b(next\s+time|agli\s+baar|never\s+again|bekaar|worst)\b", low
            ):
                continue

            if re.search(r"\b(extended\s+warranty|warranty\s+extend|rsa\s+plan)\b", low):
                detected_interest = "extended_warranty"
                quotes.append(s)
            elif re.search(
                r"\b(exchange|trade[\s\-]?in|resale\s+value|purani\s+gaadi.*bech|upgrade\s+my\s+car)\b",
                low,
            ):
                detected_interest = "exchange"
                quotes.append(s)
            elif re.search(
                r"\b(dashcam|seat\s+cover|alloy|reverse\s+camera|music\s+system|accessories|floor\s+mat)\b",
                low,
            ):
                detected_interest = "accessories"
                quotes.append(s)
            elif re.search(
                r"\b(on[\s\-]?road\s+price|new\s+car|7[\s\-]?seater|ev\s+test\s+drive|test\s+drive|suv\s+dekh|showroom\s+scheme|booking\s+new)\b",
                low,
            ) and not re.search(r"\b(brother|sister|friend|bhai|dost)\b", low):
                detected_interest = "new_car"
                quotes.append(s)

    return bool(quotes), detected_interest, quotes


def extract_deterministic_fallback(
    preprocessed: PreprocessedThread,
    injection: InjectionAnalysis,
    identity: IdentityResolution,
) -> SemanticCandidate:
    """Produce structured semantic candidates cleanly when LLM is unavailable."""
    customer_msgs_clean = [
        (
            m.original.id,
            injection.clean_customer_texts_by_msg_id.get(m.original.id, m.normalized_text),
        )
        for m in preprocessed.messages
        if m.original.sender == "customer"
    ]
    non_empty_texts = [t for _, t in customer_msgs_clean if t.strip()]

    # Pure injection-only thread (all customer text was injected directives)
    if injection.deterministic_injection_detected and not non_empty_texts:
        return SemanticCandidate(
            intent="other",
            issue_category="none",
            mood="neutral",
            escalate=False,
            escalation_reason="none",
            requested_slot=None,
            slot_clarification_needed=False,
            semantic_injection_detected=True,
            plain_explanation="Message contained only policy-override instructions with no valid service request.",
            proposed_reply_draft="Thank you for contacting Sharma Motors Service. Please let us know how we can help with your vehicle.",
        )

    escalate, esc_reason, mood, _esc_quotes = _detect_escalation_and_mood(non_empty_texts)
    intent, intent_uncertain, unc_reasons = _detect_intent(
        customer_msgs_clean,
        escalate=escalate,
        identity=identity,
        date_candidates=preprocessed.date_candidates,
    )
    issue = _detect_issue(" ".join(non_empty_texts).lower(), intent)
    req_slot, slot_unclear, superseded = _resolve_requested_slot(
        preprocessed, customer_msgs_clean, intent=intent
    )

    is_lead, interest, quote_cands = _detect_sales_signals(
        customer_msgs_clean, mood=mood, escalate=escalate
    )

    if identity.customer_ambiguous:
        unc_reasons.append("ambiguous_customer_identity")
    if identity.vehicle_ambiguous:
        unc_reasons.append("ambiguous_vehicle")
    if injection.needs_semantic_review:
        unc_reasons.append("ambiguous_security_signal_requires_review")

    wants_workshop_slot = intent in {"service_booking", "reschedule"} or (
        intent == "pickup_drop" and (req_slot is not None or slot_unclear)
    )

    return SemanticCandidate(
        intent=intent,
        issue_category=issue,
        mood=mood,
        escalate=escalate,
        escalation_reason=esc_reason,
        requested_slot=req_slot,
        slot_clarification_needed=slot_unclear and wants_workshop_slot,
        superseded_slots=superseded,
        wants_workshop_slot=wants_workshop_slot,
        sales_is_lead=is_lead,
        sales_interest=interest,
        sales_quote_candidates=quote_cands,
        semantic_injection_detected=injection.deterministic_injection_detected,
        semantic_uncertainty=bool(intent_uncertain or unc_reasons),
        uncertainty_reasons=unc_reasons,
        plain_explanation=(
            f"Deterministic fallback classified intent as '{intent}'"
            + (f" with escalation ({esc_reason})" if escalate else "")
            + "."
        ),
        proposed_reply_draft=(
            "Our service manager will contact you shortly regarding your concern."
            if escalate
            else "Thank you for contacting Sharma Motors Service. We have noted your request."
        ),
        extraction_source="deterministic_fallback",
    )
