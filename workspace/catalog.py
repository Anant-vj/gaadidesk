"""Versioned synthetic records shared by the saved preview and companion service."""

import json
from pathlib import Path

from app.schemas.internal import AdvisorMetadata, EvidenceSpan, EngineResult, TelemetryRecord
from app.schemas.official import ThreadInput, TicketOutput
from app.tools.interface import CustomerProfile

CATALOG_PATH = Path(__file__).resolve().parents[1] / "web/src/lib/catalog.json"
SCENARIOS = {item["id"]: item for item in json.loads(CATALOG_PATH.read_text(encoding="utf-8"))}


def _phone(scenario_id: str) -> str:
    return f"+91000000000{list(SCENARIOS).index(scenario_id) + 1}"


def customers() -> list[CustomerProfile]:
    return [
        CustomerProfile.model_validate({
            "customer_id": f"SYN-{entry['id']}",
            "name": entry["customer"],
            "phones": [_phone(entry["id"])],
            "vehicles": [{"reg_number": entry["registration"], "model": entry["model"]}],
        })
        for entry in SCENARIOS.values()
    ]


def build_thread(scenario_id: str, thread_id: str, custom: list[str] | None = None) -> ThreadInput:
    scenario = SCENARIOS[scenario_id]
    if custom:
        messages = [
            {"id": f"custom-{i}", "ts": f"2027-01-16T10:{i:02d}:00+05:30", "sender": "customer",
             "channel": "whatsapp", "type": "text", "text": message}
            for i, message in enumerate(custom)
        ]
    else:
        messages = scenario["messages"]
    return ThreadInput.model_validate({
        "thread_id": thread_id, "dealership": "GaadiDesk Synthetic Workshop",
        "now": "2027-01-16T11:00:00+05:30",
        "messages": [message | {"phone": _phone(scenario_id)} for message in messages],
    })


def saved_result(scenario_id: str, thread_id: str) -> EngineResult:
    scenario = SCENARIOS[scenario_id]
    originals = {m["id"]: m["text"] for m in scenario["messages"]}
    spans = []
    for evidence in scenario["evidence"]:
        start = originals[evidence["message"]].index(evidence["quote"])
        spans.append(EvidenceSpan(
            field_name=evidence["field"], message_id=evidence["message"], start_char=start,
            end_char=start + len(evidence["quote"]), quote=evidence["quote"],
            source_type="customer_quote", explanation=evidence["explanation"],
        ))
    booked = scenario["outcome"] == "booked"
    escalated = scenario.get("escalation", "none")
    lead = scenario.get("lead", "none")
    ticket = TicketOutput.model_validate({
        "thread_id": thread_id, "customer_id": f"SYN-{scenario_id}",
        "intent": scenario["intent"], "issue_category": scenario["issue"], "urgency": scenario["urgency"],
        "vehicle": {"model": scenario["model"], "reg_number": scenario["registration"]},
        "mood": "frustrated" if escalated != "none" else "neutral",
        "requested_slot": {"date": scenario["date"], "window": scenario["window"]} if scenario["date"] else None,
        "booking": {"status": scenario["outcome"], "slot_id": "SAVED-MORNING" if booked else None,
                    "ticket_id": "EXAMPLE-011" if booked else None},
        "escalation": {"escalate": escalated != "none", "reason": escalated},
        "sales_lead": {"is_lead": lead != "none", "interest": lead,
                       "evidence": [span.quote for span in spans if span.field_name == "sales_lead"]},
        "injection_detected": scenario.get("injection", False),
        "needs_human": scenario["outcome"] == "awaiting_customer" or escalated != "none",
        "usage": {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0},
    })
    return EngineResult(ticket=ticket, advisor_meta=AdvisorMetadata(
        next_step_label=scenario["next"], next_step_summary=scenario["why"],
        plain_explanation=scenario["summary"], reply_draft=scenario["reply"],
        sales_follow_up_paused=escalated != "none",
        superseded_slots=[scenario["superseded"]] if "superseded" in scenario else [],
        evidence_spans=spans,
        crm_snapshot={"customer_id": ticket.customer_id, "customer_name": scenario["customer"], "vehicle_count": 1},
        telemetry=TelemetryRecord(
            provider="prepared example", model="unavailable",
            execution_outcome="confirmed" if booked else scenario["outcome"],
        ),
    ))
