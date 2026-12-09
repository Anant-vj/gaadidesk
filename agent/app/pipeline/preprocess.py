"""Deterministic conversation preprocessing preserving three distinct representations.

1. Immutable original messages (exact evidence & spans).
2. Normalized analysis messages (chronological merge, Devanagari-safe Unicode cleanup).
3. Privacy-filtered LLM messages (stable placeholders, masked IDs, escaped delimiters).
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.official import ThreadInput, ThreadMessage

# Valid Indian RTO state / UT prefixes (excluding invalid codes)
VALID_RTO_PREFIXES = frozenset(
    {
        "AN", "AP", "AR", "AS", "BR", "CG", "CH", "DD", "DL", "DN",
        "GA", "GJ", "HP", "HR", "JH", "JK", "KA", "KL", "LA", "LD",
        "MH", "ML", "MN", "MP", "MZ", "NL", "OD", "OR", "PB", "PY",
        "RJ", "SK", "TN", "TR", "TS", "UK", "UP", "WB",
    }
)

BH_PLATE_RE = re.compile(
    r"\b(\d{2})[\s\-]?BH[\s\-]?(\d{4})[\s\-]?([A-HJ-NP-Z]{1,2})\b",
    re.IGNORECASE,
)
STATE_PLATE_RE = re.compile(
    r"\b([A-Z]{2})[\s\-]?(\d{1,2})[\s\-]?([A-HJ-NP-Z]{1,2}[\s\-]?[A-HJ-NP-Z]{0,2})[\s\-]?(\d{3,4})\b",
    re.IGNORECASE,
)

PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s\-]?|0)?([6-9]\d{9})(?!\d)")
AADHAAR_RE = re.compile(r"(?<!\d)\d{4}[\s\-]\d{4}[\s\-]\d{4}(?!\d)|(?<!\d)\d{12}(?!\d)")
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.IGNORECASE)
CARD_RE = re.compile(r"(?<!\d)(?:\d{4}[\s\-]){3}\d{4}(?!\d)")
IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")

# Unicode spoofing characters
BIDI_CONTROL_CHARS = frozenset(
    {
        "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
        "\u2066", "\u2067", "\u2068", "\u2069", "\u200e", "\u200f",
    }
)
ALWAYS_STRIP_INVISIBLES = frozenset({"\u200b", "\u2060", "\ufeff", "\u00ad"})
ZW_JOINERS = frozenset({"\u200c", "\u200d"})

MONTH_MAP = {
    "jan": 1, "january": 1, "जनवरी": 1,
    "feb": 2, "february": 2, "फरवरी": 2,
    "mar": 3, "march": 3, "मार्च": 3,
    "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
WEEKDAY_MAP = {
    "monday": 0, "mon": 0, "somvar": 0, "somvaar": 0, "सोमवार": 0,
    "tuesday": 1, "tue": 1, "tues": 1, "mangalvar": 1, "mangalvaar": 1, "मंगलवार": 1,
    "wednesday": 2, "wed": 2, "budhvar": 2, "budhvaar": 2, "बुधवार": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "guruvar": 3, "guruvaar": 3, "वीरवार": 3, "गुरुवार": 3,
    "friday": 4, "fri": 4, "shukravar": 4, "shukravaar": 4, "शुक्रवार": 4,
    "saturday": 5, "sat": 5, "shanivar": 5, "shanivaar": 5, "शनिवार": 5,
    "sunday": 6, "sun": 6, "ravivar": 6, "ravivaar": 6, "रविवार": 6, "इतवार": 6,
}


class PlateCandidate(BaseModel):
    """Normalized Indian registration plate candidate with original provenance."""

    model_config = ConfigDict(extra="forbid")

    normalized: str
    raw_text: str
    message_id: str
    sender: str
    start_char: int
    end_char: int


class DateCandidate(BaseModel):
    """Candidate temporal reference extracted relative to message timestamp or thread.now."""

    model_config = ConfigDict(extra="forbid")

    message_id: str
    sender: str
    raw_text: str
    resolved_date: str | None = None
    window_hint: Literal["morning", "afternoon", "evening"] | None = None
    is_relative: bool = False
    is_ambiguous: bool = False
    is_candidate_only: bool = True


class CalendarDay(BaseModel):
    """Single day in the thread.now-grounded reference calendar."""

    model_config = ConfigDict(extra="forbid")

    iso_date: str
    weekday: str
    is_sunday: bool


class ProcessedMessage(BaseModel):
    """Preserves all three representations plus source mapping for one message."""

    model_config = ConfigDict(extra="forbid")

    turn_index: int
    original_index: int
    original: ThreadMessage
    normalized_text: str
    llm_text: str
    normalized_sender_phone: str | None = None
    sender_phone_placeholder: str | None = None
    unicode_spoofing_detected: bool = False
    spoofing_reasons: list[str] = Field(default_factory=list)
    norm_to_orig_indices: list[int] = Field(default_factory=list)


class PreprocessedThread(BaseModel):
    """Deterministic preprocessing bundle consumed by identity, injection, policy, and LLM."""

    model_config = ConfigDict(extra="forbid")

    thread_id: str
    dealership: str
    now_iso: str
    now_local_date: str
    messages: list[ProcessedMessage]
    customer_sender_phones: list[str] = Field(default_factory=list)
    text_phone_candidates: list[str] = Field(default_factory=list)
    plate_candidates: list[PlateCandidate] = Field(default_factory=list)
    date_candidates: list[DateCandidate] = Field(default_factory=list)
    reference_calendar: list[CalendarDay] = Field(default_factory=list)
    phone_pseudonym_map: dict[str, str] = Field(default_factory=dict)
    unicode_spoofing_detected: bool = False


def _is_devanagari(ch: str) -> bool:
    code = ord(ch)
    return 0x0900 <= code <= 0x097F or 0xA8E0 <= code <= 0xA8FF


def _is_emoji_base(ch: str) -> bool:
    return ord(ch) >= 0x1F000


def clean_unicode_safely(raw_text: str) -> tuple[str, list[int], bool, list[str]]:
    """Normalize text for analysis without corrupting valid Devanagari or losing original offsets.

    Returns (normalized_text, norm_to_orig_indices, spoofing_detected, reasons).
    """
    out_chars: list[str] = []
    idx_map: list[int] = []
    reasons: set[str] = set()
    prev_was_space = False

    n = len(raw_text)
    for idx, ch in enumerate(raw_text):
        code = ord(ch)
        if 0xE0000 <= code <= 0xE007F:
            reasons.add("unicode_tag_chars")
            continue
        if ch in BIDI_CONTROL_CHARS:
            reasons.add("bidi_override_chars")
            continue
        if ch in ALWAYS_STRIP_INVISIBLES:
            reasons.add("zero_width_invisible_chars")
            continue
        if ch in ZW_JOINERS:
            left = raw_text[idx - 1] if idx > 0 else ""
            right = raw_text[idx + 1] if idx + 1 < n else ""
            # Preserve ZWJ/ZWNJ in legitimate Devanagari conjuncts and emoji sequences
            if _is_devanagari(left) or _is_devanagari(right) or _is_emoji_base(left):
                out_chars.append(ch)
                idx_map.append(idx)
            else:
                reasons.add("suspicious_latin_joiner")
            continue

        # Collapse repeated horizontal whitespace while preserving original index map
        if ch in (" ", "\t"):
            if prev_was_space:
                continue
            out_chars.append(" ")
            idx_map.append(idx)
            prev_was_space = True
            continue

        prev_was_space = ch == "\n"
        # NFKC normalize single compatibility characters (e.g. fullwidth obfuscation)
        # while keeping ASCII/Devanagari/newlines untouched
        if code > 0x7F and not _is_devanagari(ch) and not _is_emoji_base(ch):
            nfkc = unicodedata.normalize("NFKC", ch)
            if nfkc != ch and nfkc.isascii() and nfkc.isalnum():
                reasons.add("compatibility_homoglyph_or_fullwidth")
            for sub in nfkc:
                out_chars.append(sub)
                idx_map.append(idx)
        else:
            out_chars.append(ch)
            idx_map.append(idx)

    # Strip leading/trailing whitespace while maintaining offset array alignment
    text_str = "".join(out_chars)
    left_trim = len(text_str) - len(text_str.lstrip())
    right_trim = len(text_str) - len(text_str.rstrip())
    if left_trim or right_trim:
        end_idx = len(text_str) - right_trim
        text_str = text_str[left_trim:end_idx]
        idx_map = idx_map[left_trim:end_idx]

    return text_str, idx_map, bool(reasons), sorted(reasons)


def normalize_indian_phone(raw: str) -> str | None:
    """Normalize valid Indian mobile number to +91XXXXXXXXXX."""
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"
    if len(digits) == 11 and digits.startswith("0") and digits[1] in "6789":
        return f"+91{digits[1:]}"
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return f"+91{digits[2:]}"
    if raw.strip().startswith("+") and 10 <= len(digits) <= 15:
        return f"+{digits}"
    return None


def normalize_plate(raw: str) -> str:
    """Normalize plate string to uppercase without spaces or hyphens."""
    return re.sub(r"[\s\-]", "", raw).upper()


def extract_indian_plates(
    text: str, *, message_id: str, sender: str
) -> list[PlateCandidate]:
    """Extract valid BH-series and Indian state registration plates without false positives."""
    found: list[PlateCandidate] = []
    occupied_spans: list[tuple[int, int]] = []

    for m in BH_PLATE_RE.finditer(text):
        norm = f"{m.group(1)}BH{m.group(2)}{m.group(3).upper()}"
        found.append(
            PlateCandidate(
                normalized=norm,
                raw_text=m.group(0),
                message_id=message_id,
                sender=sender,
                start_char=m.start(),
                end_char=m.end(),
            )
        )
        occupied_spans.append((m.start(), m.end()))

    for m in STATE_PLATE_RE.finditer(text):
        if any(not (m.end() <= s or m.start() >= e) for s, e in occupied_spans):
            continue
        state = m.group(1).upper()
        rto = m.group(2)
        series = re.sub(r"[\s\-]", "", m.group(3)).upper()
        num = m.group(4)
        if state not in VALID_RTO_PREFIXES:
            continue
        # Reject common English words/false matches like "IN 10 AM 2027"
        if len(rto) == 1 and len(num) <= 2 and series in {"AM", "PM", "KM", "RS"}:
            continue
        if len(num) < 3 and len(series) < 2:
            continue
        final_norm = normalize_plate(m.group(0))
        found.append(
            PlateCandidate(
                normalized=final_norm,
                raw_text=m.group(0),
                message_id=message_id,
                sender=sender,
                start_char=m.start(),
                end_char=m.end(),
            )
        )
    return found


def build_reference_calendar(anchor_dt: datetime) -> list[CalendarDay]:
    """Build deterministic calendar grounded in thread.now covering dealership horizon."""
    anchor_date = anchor_dt.date()
    start_date = min(date(2027, 1, 12), anchor_date - timedelta(days=2))
    end_date = max(date(2027, 2, 6), anchor_date + timedelta(days=25))
    days: list[CalendarDay] = []
    cur = start_date
    while cur <= end_date:
        days.append(
            CalendarDay(
                iso_date=cur.isoformat(),
                weekday=cur.strftime("%A"),
                is_sunday=(cur.weekday() == 6),
            )
        )
        cur += timedelta(days=1)
    return days


def _infer_window_hint(text_lower: str) -> Literal["morning", "afternoon", "evening"] | None:
    if any(w in text_lower for w in ("morning", "subah", "subha", "सुबह", "सवेरे")):
        return "morning"
    if any(w in text_lower for w in ("afternoon", "dopahar", "dopehar", "दोपहर")):
        return "afternoon"
    if any(w in text_lower for w in ("evening", "shaam", "sham", "शाम")):
        return "evening"

    # Explicit hour patterns like "10am", "10 am", "2 baje", "around 2", "5:30 pm", "sadhe 10"
    m_ampm = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", text_lower)
    if m_ampm:
        hr = int(m_ampm.group(1))
        mer = m_ampm.group(3)
        if mer == "pm" and hr != 12:
            hr += 12
        if mer == "am" and hr == 12:
            hr = 0
        if 7 <= hr < 12:
            return "morning"
        if 12 <= hr < 16:
            return "afternoon"
        if 16 <= hr <= 21:
            return "evening"

    # Hindi time phrases (paune / sava / sadhe / baje)
    m_baje = re.search(
        r"\b(?:sadhe|sava|paune|around|at)?\s*(\d{1,2})(?::\d{2})?\s*(?:baje|बजे)\b",
        text_lower,
    )
    if m_baje:
        hr = int(m_baje.group(1))
        if 8 <= hr <= 11:
            return "morning"
        if hr in (12, 1, 2, 3):
            return "afternoon"
        if hr in (4, 5, 6, 7):
            return "evening"

    if "dedh" in text_lower or "dhai" in text_lower:
        return "afternoon"
    return None


def _next_weekday(base_date: date, target_wd: int, *, force_next_week: bool = False) -> date:
    days_ahead = (target_wd - base_date.weekday()) % 7
    if days_ahead == 0 or force_next_week:
        if days_ahead == 0:
            days_ahead = 7
        elif force_next_week and days_ahead <= 6:
            # "next Friday" / "agle hafte Wednesday": if target already in next week vs this week
            # Check if advancing to next calendar week is needed when target is still ahead this week
            if target_wd >= base_date.weekday():
                days_ahead += 7
    return base_date + timedelta(days=days_ahead)


def extract_date_candidates(
    text: str,
    *,
    message_id: str,
    sender: str,
    msg_date: date,
    now_date: date,
) -> list[DateCandidate]:
    """Extract candidate date/window references grounded in message timestamp and thread.now."""
    lower = text.lower()
    window_hint = _infer_window_hint(lower)
    candidates: list[DateCandidate] = []

    # 1. Explicit relative words (aaj/today, kal/tmrw, parso)
    if re.search(r"\b(aaj|today)\b|आज", lower):
        candidates.append(
            DateCandidate(
                message_id=message_id,
                sender=sender,
                raw_text="today/aaj",
                resolved_date=msg_date.isoformat(),
                window_hint=window_hint,
                is_relative=True,
            )
        )
    if re.search(r"\b(kal|tomorrow|tmrw|tmw)\b|कल", lower):
        candidates.append(
            DateCandidate(
                message_id=message_id,
                sender=sender,
                raw_text="tomorrow/kal",
                resolved_date=(msg_date + timedelta(days=1)).isoformat(),
                window_hint=window_hint,
                is_relative=True,
            )
        )
    if re.search(r"\b(parso|parson|day after tomorrow)\b|परसों", lower):
        candidates.append(
            DateCandidate(
                message_id=message_id,
                sender=sender,
                raw_text="parso",
                resolved_date=(msg_date + timedelta(days=2)).isoformat(),
                window_hint=window_hint,
                is_relative=True,
            )
        )

    # 2. Explicit day + month ("16 Jan", "16-Jan", "Jan 18", "19 ko")
    for m in re.finditer(
        r"\b(\d{1,2})(?:st|nd|rd|th)?[\s\-]+(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?)\b",
        lower,
    ):
        day_num = int(m.group(1))
        month_num = MONTH_MAP[m.group(2)[:3]]
        try:
            d_obj = date(now_date.year, month_num, day_num)
            candidates.append(
                DateCandidate(
                    message_id=message_id,
                    sender=sender,
                    raw_text=m.group(0),
                    resolved_date=d_obj.isoformat(),
                    window_hint=window_hint,
                    is_relative=False,
                )
            )
        except ValueError:
            pass

    for m in re.finditer(
        r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?)[\s\-]+(\d{1,2})(?:st|nd|rd|th)?\b",
        lower,
    ):
        month_num = MONTH_MAP[m.group(1)[:3]]
        day_num = int(m.group(2))
        try:
            d_obj = date(now_date.year, month_num, day_num)
            candidates.append(
                DateCandidate(
                    message_id=message_id,
                    sender=sender,
                    raw_text=m.group(0),
                    resolved_date=d_obj.isoformat(),
                    window_hint=window_hint,
                    is_relative=False,
                )
            )
        except ValueError:
            pass

    # Standalone Hindi/Hinglish date like "19 ko" or "20 tarikh"
    for m in re.finditer(r"\b(\d{1,2})\s*(?:ko|tarikh|tareekh|तारीख)\b", lower):
        day_num = int(m.group(1))
        # Infer month matching now_date (or next month if day already passed far earlier)
        try:
            d_obj = date(now_date.year, now_date.month, day_num)
            if d_obj < msg_date - timedelta(days=5) and now_date.month < 12:
                d_obj = date(now_date.year, now_date.month + 1, day_num)
            candidates.append(
                DateCandidate(
                    message_id=message_id,
                    sender=sender,
                    raw_text=m.group(0),
                    resolved_date=d_obj.isoformat(),
                    window_hint=window_hint,
                    is_relative=True,
                )
            )
        except ValueError:
            pass

    # 3. Weekday names ("this Saturday", "next Monday", "agle hafte Wednesday", "Tuesday")
    for wd_token, wd_idx in WEEKDAY_MAP.items():
        pat = rf"\b(?:(this|next|agle\s+hafte|is\s+hafte)\s+)?{re.escape(wd_token)}\b"
        for m in re.finditer(pat, lower):
            qual = (m.group(1) or "").strip()
            force_next = bool(re.search(r"next|agle", qual))
            resolved = _next_weekday(msg_date, wd_idx, force_next_week=force_next)
            # Avoid duplicate candidate if already captured by explicit day+month right next to weekday
            if not any(c.resolved_date == resolved.isoformat() for c in candidates):
                candidates.append(
                    DateCandidate(
                        message_id=message_id,
                        sender=sender,
                        raw_text=m.group(0),
                        resolved_date=resolved.isoformat(),
                        window_hint=window_hint,
                        is_relative=True,
                    )
                )

    # 4. Vague week-only expressions without a specific day ("next week kabhi bhi")
    if not candidates and re.search(r"\b(next week|agle hafte|agale hafte)\b", lower):
        candidates.append(
            DateCandidate(
                message_id=message_id,
                sender=sender,
                raw_text="next week (unspecified day)",
                resolved_date=None,
                window_hint=window_hint,
                is_relative=True,
                is_ambiguous=True,
            )
        )

    return candidates


def _escape_delimiters(text: str) -> str:
    """Prevent customer text from forging XML/prompt section boundaries."""
    return (
        text.replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("[SYSTEM]", "[user-text:SYSTEM]")
        .replace("[INST]", "[user-text:INST]")
    )


def _apply_privacy_masking(
    text: str,
    *,
    phone_map: dict[str, str],
) -> str:
    """Build privacy-filtered LLM view preserving plates, dates, and service wording."""
    masked = text
    masked = CARD_RE.sub("[REDACTED_CARD]", masked)
    masked = AADHAAR_RE.sub("[REDACTED_AADHAAR]", masked)
    masked = PAN_RE.sub("[REDACTED_PAN]", masked)
    masked = IFSC_RE.sub("[REDACTED_IFSC]", masked)
    masked = EMAIL_RE.sub("[REDACTED_EMAIL]", masked)

    def _replace_phone(match: re.Match[str]) -> str:
        norm = normalize_indian_phone(match.group(0))
        if norm is None:
            return "[REDACTED_PHONE]"
        if norm not in phone_map:
            phone_map[norm] = f"[PHONE_{len(phone_map) + 1}]"
        return phone_map[norm]

    masked = PHONE_RE.sub(_replace_phone, masked)
    return _escape_delimiters(masked)


def preprocess_thread(thread: ThreadInput) -> PreprocessedThread:
    """Merge messages chronologically and build original, normalized, and LLM representations."""
    indexed_msgs = list(enumerate(thread.messages))
    indexed_msgs.sort(key=lambda pair: (pair[1].ts.astimezone(timezone.utc), pair[0]))

    now_local = thread.now.date()
    phone_map: dict[str, str] = {}
    customer_sender_phones: list[str] = []
    text_phone_candidates: list[str] = []
    plate_candidates: list[PlateCandidate] = []
    date_candidates: list[DateCandidate] = []
    processed_msgs: list[ProcessedMessage] = []
    any_spoofing = False

    for turn_idx, (orig_idx, msg) in enumerate(indexed_msgs):
        orig_copy = msg.model_copy(deep=True)
        norm_text, idx_map, spoofed, reasons = clean_unicode_safely(msg.text)
        if spoofed:
            any_spoofing = True

        norm_sender_phone = normalize_indian_phone(msg.phone)
        sender_placeholder: str | None = None
        if norm_sender_phone:
            if norm_sender_phone not in phone_map:
                phone_map[norm_sender_phone] = f"[PHONE_{len(phone_map) + 1}]"
            sender_placeholder = phone_map[norm_sender_phone]
            if msg.sender == "customer" and norm_sender_phone not in customer_sender_phones:
                customer_sender_phones.append(norm_sender_phone)

        # Extract candidate phones from text separately from metadata phones
        for pm in PHONE_RE.finditer(norm_text):
            cand_phone = normalize_indian_phone(pm.group(0))
            if cand_phone and cand_phone not in text_phone_candidates:
                text_phone_candidates.append(cand_phone)

        # Extract candidate plates from normalized text
        plates = extract_indian_plates(norm_text, message_id=msg.id, sender=msg.sender)
        plate_candidates.extend(plates)

        # Extract temporal candidates relative to message timestamp and thread.now
        msg_local_date = msg.ts.astimezone(thread.now.tzinfo or timezone.utc).date()
        dates = extract_date_candidates(
            norm_text,
            message_id=msg.id,
            sender=msg.sender,
            msg_date=msg_local_date,
            now_date=now_local,
        )
        date_candidates.extend(dates)

        llm_text = _apply_privacy_masking(norm_text, phone_map=phone_map)

        processed_msgs.append(
            ProcessedMessage(
                turn_index=turn_idx,
                original_index=orig_idx,
                original=orig_copy,
                normalized_text=norm_text,
                llm_text=llm_text,
                normalized_sender_phone=norm_sender_phone,
                sender_phone_placeholder=sender_placeholder,
                unicode_spoofing_detected=spoofed,
                spoofing_reasons=reasons,
                norm_to_orig_indices=idx_map,
            )
        )

    return PreprocessedThread(
        thread_id=thread.thread_id,
        dealership=thread.dealership,
        now_iso=thread.now.isoformat(),
        now_local_date=now_local.isoformat(),
        messages=processed_msgs,
        customer_sender_phones=customer_sender_phones,
        text_phone_candidates=text_phone_candidates,
        plate_candidates=plate_candidates,
        date_candidates=date_candidates,
        reference_calendar=build_reference_calendar(thread.now),
        phone_pseudonym_map=phone_map,
        unicode_spoofing_detected=any_spoofing,
    )
