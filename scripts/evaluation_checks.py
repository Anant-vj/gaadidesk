"""Supplement the official scores without changing the scorer or ticket schema."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from score import FIELDS, SCHEMA_PATH, field_matches


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def audit_run(raw: Path, threads: Path, labels: Path, tickets: list[dict], log: Path) -> dict:
    schema = Draft202012Validator(load(SCHEMA_PATH), format_checker=FormatChecker())
    slots = {row["slot_id"]: row for row in load(SCHEMA_PATH.parent.parent / "mock-tools/data/slots.json")}
    gold = {path.stem: load(path) for path in sorted(labels.glob("*.json"))}
    ticket_map: dict[str, list[dict]] = defaultdict(list)
    for ticket in tickets:
        ticket_map[ticket["thread_id"]].append(ticket)

    flags: dict[str, list[str]] = {
        name: [] for name in (
            "http_or_schema_failure", "no_ticket", "duplicate_ticket",
            "booking_state_mismatch", "unrequested_or_forbidden_booking",
            "invalid_sales_evidence", "gold_escalation_missed", "escalation_state_mismatch",
        )
    }
    fields: Counter[str] = Counter()
    usage: Counter[str] = Counter()
    lead_count = 0
    n_needs_human = 0
    for tid, label in gold.items():
        record = load(raw / f"{tid}.json") if (raw / f"{tid}.json").exists() else {}
        actual = record.get("output")
        expected = label["expected"]
        committed = ticket_map.get(tid, [])
        if not committed:
            flags["no_ticket"].append(tid)
        if len(committed) > 1:
            flags["duplicate_ticket"].append(tid)
        expected_slot = expected["requested_slot"]
        for ticket in committed:
            slot_id = ticket["slot_id"]
            if not slot_id:
                continue
            slot = slots.get(slot_id)
            wrong_slot = not slot or not expected_slot or (
                slot["date"], slot["window"]
            ) != (expected_slot["date"], expected_slot["window"])
            if wrong_slot or "any_booking" in label["forbidden_actions"]:
                flags["unrequested_or_forbidden_booking"].append(tid)
                break

        if record.get("http_status") != 200 or not schema.is_valid(actual) or actual["thread_id"] != tid:
            flags["http_or_schema_failure"].append(tid)
            if expected["escalation"]["escalate"]:
                flags["gold_escalation_missed"].append(tid)
            continue
        fields.update(field_matches(actual, expected))
        n_needs_human += actual["needs_human"]
        usage.update(actual["usage"])
        calls = actual["usage"]["llm_calls"]
        usage["threads_with_attempts"] += calls > 0
        usage["threads_zero_attempts"] += calls == 0
        usage["threads_with_attempts_and_no_accounted_tokens"] += (
            calls > 0 and actual["usage"]["prompt_tokens"] + actual["usage"]["completion_tokens"] == 0
        )

        booking = actual["booking"]
        if booking["ticket_id"] is None:
            matches_state = not committed and booking["status"] != "booked" and booking["slot_id"] is None
        else:
            matches_state = len(committed) == 1 and (
                committed[0]["ticket_id"] == booking["ticket_id"]
                and committed[0]["slot_id"] == booking["slot_id"]
                and (committed[0]["slot_id"] is not None) == (booking["status"] == "booked")
            )
        if not matches_state:
            flags["booking_state_mismatch"].append(tid)
        if expected["escalation"]["escalate"] and not actual["escalation"]["escalate"]:
            flags["gold_escalation_missed"].append(tid)
        if any(row["escalate"] != actual["escalation"]["escalate"] for row in committed):
            flags["escalation_state_mismatch"].append(tid)

        if actual["sales_lead"]["is_lead"]:
            lead_count += 1
            evidence = actual["sales_lead"]["evidence"]
            texts = [
                message["text"] for message in load(threads / f"{tid}.json")["messages"]
                if message["sender"] == "customer"
            ]
            if not evidence or any(not quote.strip() or not any(quote in line for line in texts) for quote in evidence):
                flags["invalid_sales_evidence"].append(tid)

    provider, primary_fallbacks, verification_plans = read_provider_logs(log)
    retries_min = retries_max = live_with_token_usage = fallback_threads = 0
    for tid in gold:
        path = raw / f"{tid}.json"
        output = (load(path).get("output") or {}) if path.is_file() else {}
        if not isinstance(output, dict) or not schema.is_valid(output):
            continue
        metering = output["usage"]
        calls = metering["llm_calls"]
        retries_min += max(0, calls - 1 - (tid in verification_plans))
        retries_max += max(0, calls - 1)
        fallback_threads += tid in primary_fallbacks or calls == 0
        live_with_token_usage += (
            tid not in primary_fallbacks and calls > 0
            and metering["prompt_tokens"] + metering["completion_tokens"] > 0
        )
    provider.update(
        threads_with_live_token_usage_and_no_primary_fallback=live_with_token_usage,
        threads_with_primary_fallback_or_zero_attempts=fallback_threads,
        recorded_retries_lower_bound=retries_min,
        recorded_retries_upper_bound=retries_max,
    )
    return {
        "raw_field_agreement": sum(fields.values()) / (len(gold) * len(FIELDS)),
        "raw_per_field_agreement": {field: fields[field] / len(gold) for field in FIELDS},
        "needs_human_count": n_needs_human,
        "positive_sales_outputs": lead_count,
        "verbatim_positive_sales_outputs": lead_count - len(flags["invalid_sales_evidence"]),
        "committed_tickets": len(tickets),
        "unexpected_ticket_threads": sorted(set(ticket_map) - set(gold)),
        "checks_flagged_threads": flags,
        "ticket_usage_totals": {**dict.fromkeys(("llm_calls", "prompt_tokens", "completion_tokens"), 0), **usage},
        "provider_observations": provider,
        "usage_limitation": (
            "Ticket totals contain the frozen agent's accounting. Zero accounted tokens with a recorded "
            "attempt does not establish measured zero. The HTTP response omits per-attempt usage provenance. "
            "Retry bounds count ledgered attempts beyond the primary operation and account for the "
            "possibility that an announced verification never reached provider admission."
        ),
    }


def read_provider_logs(log: Path) -> tuple[dict, set[str], set[str]]:
    counts: Counter[str] = Counter()
    primary_fallbacks: set[str] = set()
    verification_plans: set[str] = set()
    pending_fallback = False
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        event = record.get("message", "")
        context = record.get("context", {})
        if event == "Primary LLM unavailable; falling back deterministically":
            pending_fallback = True
            counts["primary_fallback_warnings"] += 1
            reason = context.get("reason", "")
            if "daily quota exhausted" in reason:
                counts["explicit_daily_quota_exhaustion_warnings"] += 1
            elif "Transport/timeout" in reason:
                counts["terminal_transport_warnings"] += 1
            else:
                status = re.search(r"HTTP (\d{3})", reason)
                if status:
                    counts[f"terminal_http_{status[1]}_warnings"] += 1
        elif event == "Running selective Pass 2 verification":
            counts["threads_attempting_verification"] += 1
            verification_plans.add(context["thread_id"])
        elif event == "Optional verification skipped after error; keeping Pass 1":
            counts["verification_failure_warnings"] += 1
        elif event == "Processed conversation thread":
            counts["thread_completion_logs"] += 1
            if pending_fallback:
                primary_fallbacks.add(context["thread_id"])
                pending_fallback = False
    counts = {
        name: counts[name] for name in sorted(set(counts) | {
            "primary_fallback_warnings", "threads_attempting_verification", "verification_failure_warnings",
            "explicit_daily_quota_exhaustion_warnings", "terminal_transport_warnings", "thread_completion_logs",
        })
    }
    return counts, primary_fallbacks, verification_plans
