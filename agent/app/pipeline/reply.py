"""Grounded customer-facing reply composer combining register-matched text with authoritative outcomes."""

from __future__ import annotations

import re

from app.pipeline.injection import sanitize_reply_draft
from app.schemas.internal import ExecutionOutcome
from app.schemas.official import BookingInfo, EscalationInfo, IntentType, RequestedSlot

# Strip any premature pre-execution promises or unauthorized pricing/estimates from LLM core text
PREMATURE_PROMISE_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:slot|appointment|booking)\s+(?:is\s+|has\s+been\s+)?(?:booked|confirmed|locked|cancelled|rescheduled)\b|"
    r"\b(?:we\s+have\s+(?:booked|confirmed|cancelled|rescheduled))\b|"
    r"\b(?:book\s+ho\s+gaya|confirm\s+ho\s+gaya|cancel\s+ho\s+gaya)\b|"
    r"\b(?:rs\.?|inr|₹)\s*\d[\d,]*\s*(?:estimate|approx|only|discount)\b|"
    r"\b(?:free\s+service|charges?\s+waived|100%\s+discount|marked\s+as\s+paid)\b"
    r")"
)


def strip_premature_claims(reply_core: str) -> str:
    """Remove sentences containing unverified booking/cancellation/pricing claims."""
    if not reply_core:
        return ""
    sentences = re.split(r"(?<=[.!?।])\s+", reply_core.strip())
    kept = [s for s in sentences if s and not PREMATURE_PROMISE_RE.search(s)]
    return " ".join(kept).strip()


def compose_grounded_reply(
    *,
    reply_core: str,
    register: str,
    intent: IntentType,
    booking: BookingInfo,
    requested_slot: RequestedSlot | None,
    escalation: EscalationInfo,
    execution_outcome: ExecutionOutcome,
    slot_reason: str | None = None,
    open_windows: list[str] | None = None,
    sales_follow_up_paused: bool = False,
) -> str:
    """Construct final grounded advisor reply draft strictly reflecting mock-tools execution."""
    if escalation.escalate:
        # Mandatory escalation overrides promotional/booking text cleanly
        if register == "hindi":
            raw = "हम आपकी असुविधा के लिए क्षमा चाहते हैं। हमारे सीनियर सर्विस मैनेजर को सूचित कर दिया गया है और वे जल्द ही आपसे संपर्क करेंगे।"
        elif register == "hinglish":
            raw = "Aapko hui pareshani ke liye maafi chahte hain. Hamare senior service manager ko alert kar diya gaya hai, woh aapko turant call karenge."
        else:
            raw = "We sincerely apologise for the inconvenience. Our senior service manager has been alerted and will call you shortly to resolve this personally."
        safe, _ = sanitize_reply_draft(raw)
        return safe

    base = strip_premature_claims(reply_core)
    if sales_follow_up_paused and base:
        # Remove any sales/exchange/upgrade sentence when mood is angry
        sentences = re.split(r"(?<=[.!?।])\s+", base)
        base = " ".join(
            s
            for s in sentences
            if not re.search(r"(?i)\b(exchange|new car|upgrade|warranty|accessories|dashcam|showroom)\b", s)
        ).strip()

    # Authoritative outcome suffix grounded strictly in mock-tools execution
    suffix = ""
    if booking.status == "booked" and booking.slot_id and requested_slot is not None:
        if register == "hindi":
            suffix = f"आपका स्लॉट {requested_slot.date} ({requested_slot.window}) के लिए बुक हो गया है (टिकट: {booking.ticket_id})।"
        elif register == "hinglish":
            suffix = f"Aapka slot {requested_slot.date} ({requested_slot.window}) ke liye book ho gaya hai (Ticket ID: {booking.ticket_id})."
        else:
            suffix = f"Your appointment is confirmed for {requested_slot.date} ({requested_slot.window}), Reference: {booking.ticket_id}."
    elif booking.status == "awaiting_customer":
        if execution_outcome == "unresolved_503":
            suffix = "Our scheduling system is temporarily unreachable; our advisor will confirm your slot availability shortly."
        elif slot_reason == "closed_sunday" and requested_slot is not None:
            if register == "hinglish":
                suffix = f"Sunday ({requested_slot.date}) ko workshop band rehta hai. Kripya Monday se Saturday ke beech koi aur din aur time window (morning/afternoon/evening) batayein."
            else:
                suffix = f"Our workshop is closed on Sunday ({requested_slot.date}). Please share another Monday–Saturday date and preferred window (morning, afternoon, or evening)."
        elif slot_reason == "out_of_range" and requested_slot is not None:
            suffix = f"The requested date ({requested_slot.date}) is outside our open booking window. Please confirm an available upcoming date."
        elif (execution_outcome == "rejected_409" or open_windows is not None) and requested_slot is not None:
            opts = ", ".join(open_windows) if open_windows else "another date/window"
            if register == "hinglish":
                suffix = f"{requested_slot.date} ({requested_slot.window}) abhi full hai. Is din available options: {opts}. Kaunsa slot confirm karein?"
            else:
                suffix = f"{requested_slot.date} ({requested_slot.window}) is currently full. Available options on that day: {opts}. Please let us know which works for you."
        else:
            if register == "hinglish":
                suffix = "Slot confirm karne ke liye kripya apni pasandida date aur time window (morning, afternoon, ya evening) batayein."
            else:
                suffix = "Please share your preferred date and time window (morning, afternoon, or evening) so we can confirm your appointment."
    elif intent == "cancel":
        if register == "hinglish":
            suffix = "Aapki cancellation request note kar li hai; hamare service advisor schedule update karke confirm karenge."
        else:
            suffix = "We have noted your cancellation request. Our service advisor will update the appointment schedule manually and confirm."
    elif execution_outcome == "unresolved_503":
        suffix = "We have noted your message; our service advisor is verifying records and will follow up shortly."

    combined = f"{base} {suffix}".strip() if base and suffix else (suffix or base or "Thank you for contacting Sharma Motors Service. Our advisor will assist you shortly.")
    safe, _ = sanitize_reply_draft(combined)
    return safe
