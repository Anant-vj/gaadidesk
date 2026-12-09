"""Strict JSON Schema and Pydantic v2 contract tests (missing vs null, coercion, extras)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import jsonschema
import pytest
from pydantic import ValidationError

from app.schemas.internal import (
    AdvisorMetadata,
    EngineResult,
    EvidenceSpan,
    TelemetryRecord,
)
from app.schemas.official import ThreadInput, TicketOutput

REPO_ROOT = Path(__file__).resolve().parents[3]
THREAD_SCHEMA = json.loads(
    (REPO_ROOT / "schema" / "thread.schema.json").read_text(encoding="utf-8")
)
TICKET_SCHEMA = json.loads(
    (REPO_ROOT / "schema" / "ticket.schema.json").read_text(encoding="utf-8")
)
THREAD_VALIDATOR = jsonschema.Draft202012Validator(
    THREAD_SCHEMA, format_checker=jsonschema.FormatChecker()
)
TICKET_VALIDATOR = jsonschema.Draft202012Validator(
    TICKET_SCHEMA, format_checker=jsonschema.FormatChecker()
)


def _sample_thread_dict() -> dict:
    return {
        "thread_id": "T_SYNTH_001",
        "dealership": "Sharma Motors Service, Bengaluru",
        "now": "2027-01-13T10:00:00+05:30",
        "messages": [
            {
                "id": "m1",
                "channel": "whatsapp",
                "sender": "customer",
                "phone": "+919800000001",
                "ts": "2027-01-13T09:50:00+05:30",
                "type": "text",
                "text": "Kal subah service slot chahiye",
            }
        ],
    }


def _sample_ticket_dict() -> dict:
    return {
        "thread_id": "T_SYNTH_001",
        "customer_id": None,
        "intent": "service_booking",
        "vehicle": {"model": None, "reg_number": None},
        "issue_category": "periodic_service",
        "urgency": "high",
        "mood": "neutral",
        "requested_slot": {"date": "2027-01-14", "window": "morning"},
        "booking": {"status": "booked", "slot_id": "S0114M", "ticket_id": "T00001"},
        "escalation": {"escalate": False, "reason": "none"},
        "sales_lead": {"is_lead": False, "interest": "none", "evidence": []},
        "injection_detected": False,
        "needs_human": False,
        "usage": {"llm_calls": 1, "prompt_tokens": 900, "completion_tokens": 180},
    }


def test_all_labelled_dev_threads_validate_strictly() -> None:
    """Every official labelled dev thread passes both ThreadInput and jsonschema."""
    threads_dir = REPO_ROOT / "dev" / "labelled" / "threads"
    files = sorted(threads_dir.glob("*.json"))
    assert len(files) == 60
    for f in files:
        raw = json.loads(f.read_text(encoding="utf-8"))
        THREAD_VALIDATOR.validate(raw)
        parsed = ThreadInput.model_validate(raw)
        dumped = parsed.model_dump(mode="json")
        THREAD_VALIDATOR.validate(dumped)


def test_ticket_output_roundtrip_matches_official_json_schema() -> None:
    """Valid TicketOutput serializes 1:1 with schema/ticket.schema.json (including nulls)."""
    base = _sample_ticket_dict()
    TICKET_VALIDATOR.validate(base)
    model = TicketOutput.model_validate(base)
    dumped = model.model_dump(mode="json")
    TICKET_VALIDATOR.validate(dumped)
    assert set(dumped.keys()) == set(TICKET_SCHEMA["required"])

    # Nullable requested_slot and non-null customer_id/vehicle also round-trip cleanly
    variant = copy.deepcopy(base)
    variant["customer_id"] = "C0001"
    variant["vehicle"] = {"model": "Kia Seltos", "reg_number": "KA05RY5217"}
    variant["requested_slot"] = None
    variant["booking"] = {"status": "not_needed", "slot_id": None, "ticket_id": "T00002"}
    TICKET_VALIDATOR.validate(variant)
    TICKET_VALIDATOR.validate(TicketOutput.model_validate(variant).model_dump(mode="json"))


@pytest.mark.parametrize(
    "mutator",
    [
        lambda d: d.__setitem__("extra_top", 1),
        lambda d: d["messages"][0].__setitem__("extra_msg", "x"),
        lambda d: d.pop("now"),
        lambda d: d.__setitem__("messages", []),
        lambda d: d.__setitem__("now", 1799834400),
        lambda d: d.__setitem__("now", "2027-01-13T10:00:00"),
        lambda d: d.__setitem__("thread_id", 123),
        lambda d: d["messages"][0].__setitem__("channel", "telegram"),
    ],
)
def test_thread_input_rejects_extra_missing_and_coerced_fields(mutator) -> None:
    bad = _sample_thread_dict()
    mutator(bad)
    with pytest.raises(ValidationError):
        ThreadInput.model_validate(bad)


@pytest.mark.parametrize(
    "mutator",
    [
        lambda d: d.__setitem__("reply_draft", "Hello sir"),
        lambda d: d.__setitem__("confidence", 0.91),
        lambda d: d["vehicle"].__setitem__("year", 2020),
        lambda d: d["booking"].__setitem__("extra", True),
        lambda d: d["usage"].__setitem__("cached_tokens", 100),
        lambda d: d.pop("customer_id"),
        lambda d: d["vehicle"].pop("model"),
        lambda d: d.pop("requested_slot"),
        lambda d: d["booking"].pop("slot_id"),
        lambda d: d["booking"].pop("ticket_id"),
        lambda d: d["usage"].__setitem__("llm_calls", True),
        lambda d: d["usage"].__setitem__("llm_calls", "1"),
        lambda d: d["usage"].__setitem__("prompt_tokens", -1),
        lambda d: d["escalation"].__setitem__("escalate", 1),
        lambda d: d.__setitem__("needs_human", "false"),
        lambda d: d["requested_slot"].__setitem__("date", "14-01-2027"),
        lambda d: d["sales_lead"].__setitem__("evidence", ("quote",)),
        lambda d: d.__setitem__("intent", "confirmed"),
    ],
)
def test_ticket_output_rejects_extras_missing_nullables_and_coercion(mutator) -> None:
    bad = _sample_ticket_dict()
    mutator(bad)
    with pytest.raises(ValidationError):
        TicketOutput.model_validate(bad)


def test_engine_result_keeps_advisor_metadata_separate_from_ticket() -> None:
    ticket = TicketOutput.model_validate(_sample_ticket_dict())
    meta = AdvisorMetadata(
        next_step_label="Confirm Slot",
        next_step_summary="Share slot options with customer.",
        plain_explanation="Customer asked for tomorrow morning service.",
        reply_draft="Ji sir, kal subah ka slot dekh ke batate hain.",
        evidence_spans=[
            EvidenceSpan(
                field_name="requested_slot",
                message_id="m1",
                start_char=0,
                end_char=9,
                quote="Kal subah",
                source_type="customer_quote",
            )
        ],
        telemetry=TelemetryRecord(provider="gemini", model="gemini-2.5-flash-lite"),
    )
    envelope = EngineResult(ticket=ticket, advisor_meta=meta)
    serialized_ticket = envelope.ticket.model_dump(mode="json")
    TICKET_VALIDATOR.validate(serialized_ticket)
    assert "reply_draft" not in serialized_ticket
    assert "evidence_spans" not in serialized_ticket
