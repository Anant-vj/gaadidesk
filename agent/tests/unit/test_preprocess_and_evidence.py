"""Unit tests for preprocessing, temporal grounding, Devanagari safety, and evidence provenance."""

from __future__ import annotations

from app.pipeline.evidence import reconstruct_customer_evidence
from app.pipeline.preprocess import extract_indian_plates, normalize_indian_phone, preprocess_thread
from app.schemas.official import ThreadInput


def test_chronological_multichannel_merge_and_identical_timestamp_stability() -> None:
    thread = ThreadInput.model_validate(
        {
            "thread_id": "T_MERGE",
            "dealership": "Sharma Motors Service, Bengaluru",
            "now": "2027-01-14T15:00:00+05:30",
            "messages": [
                {
                    "id": "m_later",
                    "channel": "sms",
                    "sender": "customer",
                    "phone": "+919811112222",
                    "ts": "2027-01-14T11:00:00+05:30",
                    "type": "text",
                    "text": "Actually make it tomorrow evening",
                },
                {
                    "id": "m_tie_1",
                    "channel": "whatsapp",
                    "sender": "customer",
                    "phone": "+919811112222",
                    "ts": "2027-01-14T09:00:00+05:30",
                    "type": "text",
                    "text": "First message on tie",
                },
                {
                    "id": "m_tie_2",
                    "channel": "sms",
                    "sender": "dealer",
                    "phone": "+919811112222",
                    "ts": "2027-01-14T09:00:00+05:30",
                    "type": "voice_note_transcript",
                    "text": "Second message on exact same timestamp",
                },
            ],
        }
    )
    pre = preprocess_thread(thread)
    assert [m.original.id for m in pre.messages] == ["m_tie_1", "m_tie_2", "m_later"]
    assert pre.messages[1].original.type == "voice_note_transcript"
    # Relative 'tomorrow' resolved against thread.now / msg.ts (2027-01-14 -> 2027-01-15)
    assert any(
        c.resolved_date == "2027-01-15" and c.window_hint == "evening"
        for c in pre.date_candidates
    )


def test_indian_plate_and_phone_normalization() -> None:
    assert normalize_indian_phone("09876543210") == "+919876543210"
    assert normalize_indian_phone("91 98765-43210") == "+919876543210"
    assert normalize_indian_phone("+91-7232425978") == "+917232425978"

    text = "My cars are ka-05 ry 5217, DL 3C AB 1234, and 22 BH 4567 AA. Call at 10 am."
    plates = extract_indian_plates(text, message_id="m1", sender="customer")
    norms = [p.normalized for p in plates]
    assert "KA05RY5217" in norms
    assert "DL03CAB1234" in norms or "DL3CAB1234" in norms
    assert "22BH4567AA" in norms
    assert all("AM" not in n for n in norms)


def test_devanagari_conjunct_preservation_and_privacy_placeholder_stability() -> None:
    # Legitimate Devanagari word using ZWJ + sensitive Aadhaar/PAN/phone/email
    hindi_text = (
        "मेरी गाड़ी का नंबर KA05MH1234 है। र\u200d्य मेरा फोन 9876543210 और दूसरा 9876543210 "
        "और पैन ABCDE1234F आधार 1234 5678 9012 और ईमेल test@example.com है। "
        "I want to exchange my old car for a new SUV."
    )
    thread = ThreadInput.model_validate(
        {
            "thread_id": "T_PII_HI",
            "dealership": "Sharma Motors Service, Bengaluru",
            "now": "2027-01-14T10:00:00+05:30",
            "messages": [
                {
                    "id": "m1",
                    "channel": "whatsapp",
                    "sender": "customer",
                    "phone": "+919876543210",
                    "ts": "2027-01-14T10:00:00+05:30",
                    "type": "text",
                    "text": hindi_text,
                }
            ],
        }
    )
    pre = preprocess_thread(thread)
    msg = pre.messages[0]

    # Original preserved verbatim
    assert msg.original.text == hindi_text
    # Legitimate Devanagari ZWJ preserved inside Hindi text
    assert "\u200d" in msg.normalized_text
    # Privacy masking applied in llm_text with stable repeated phone placeholder
    assert "ABCDE1234F" not in msg.llm_text and "[REDACTED_PAN]" in msg.llm_text
    assert "1234 5678 9012" not in msg.llm_text and "[REDACTED_AADHAAR]" in msg.llm_text
    assert "test@example.com" not in msg.llm_text and "[REDACTED_EMAIL]" in msg.llm_text
    assert msg.llm_text.count("[PHONE_1]") == 2
    assert "KA05MH1234" in msg.llm_text  # Vehicle plate preserved for reasoning

    # Verbatim evidence reconstruction preserves exact original substring & rejects paraphrases/masks
    quotes, spans = reconstruct_customer_evidence(
        [
            "I want to exchange my old car for a new SUV.",
            "[PHONE_1] wants exchange",
            "Paraphrased nonexistent sales sentence",
        ],
        pre,
    )
    assert quotes == ["I want to exchange my old car for a new SUV."]
    assert len(spans) == 1
    assert spans[0].message_id == "m1"
    assert hindi_text[spans[0].start_char : spans[0].end_char] == quotes[0]


def test_evidence_reconstruction_across_normalized_whitespace() -> None:
    raw = "Please share   on-road price   for new Glanza."
    thread = ThreadInput.model_validate(
        {
            "thread_id": "T_NORM_EVID",
            "dealership": "Sharma Motors Service, Bengaluru",
            "now": "2027-01-14T10:00:00+05:30",
            "messages": [
                {
                    "id": "m1",
                    "channel": "whatsapp",
                    "sender": "customer",
                    "phone": "+919800000010",
                    "ts": "2027-01-14T10:00:00+05:30",
                    "type": "text",
                    "text": raw,
                }
            ],
        }
    )
    pre = preprocess_thread(thread)
    quotes, spans = reconstruct_customer_evidence(
        ["Please share on-road price for new Glanza."], pre
    )
    assert len(quotes) == 1
    assert quotes[0] == raw
    assert spans[0].start_char == 0 and spans[0].end_char == len(raw)
