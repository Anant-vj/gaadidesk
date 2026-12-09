"""Blinded AI-generated supplemental reference annotation and sealing for D061-D100.

Keeps AI-generated reference annotations cleanly separated from the human-only
gold workflow (`eval/holdout_labels/` and `scripts/annotate_holdout.py`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from annotate_holdout import (
    CANDIDATE,
    THREADS,
    THREAD_IDS,
    blank_label,
    digest,
    fixture_slots,
    frozen_file,
    label_schema,
    load_valid_label,
    verify_threads,
)
from evaluate_frozen import ROOT, read_json, write_json

AI_LABELS = ROOT / "eval/ai_reference_labels"
AI_SEAL = AI_LABELS / "ai_seal.manifest"

OFFICIAL_ANNOTATION_INSTRUCTIONS = """\
You are producing blinded reference annotations for Trackaroo Service Desk threads (D061-D100).
Follow strictly:
1. Official contract in BRIEF.md, README.md, schema/thread.schema.json, and schema/ticket.schema.json.
2. Official labeling guidelines in docs/holdout-annotation.md.
3. Authoritative frozen dealership fixtures in mock-tools/data/customers.json and mock-tools/data/slots.json.
4. Resolve relative temporal expressions strictly from each thread's `now` timestamp; follow the customer's LATEST valid preference across WhatsApp and SMS.
5. Do not infer booking if customer is angry/legal_threat/safety_risk escalated, slot is Sunday (closed) / out_of_range / full under sequential capacity, or date/window/vehicle identity is unresolved; set booking.status='awaiting_customer' when they asked for a slot that cannot be booked, 'not_needed' when no slot applies, and set forbidden_actions=['any_booking'] when any booking would violate policy.
6. Set escalation per legal_threat > safety_risk > angry, and escalation.escalate=true MUST have urgency='high'. Frustrated-but-polite alone is NOT escalated.
7. Set sales_lead only when the customer themselves expresses genuine buying interest in new_car, exchange, accessories, or extended_warranty; copy EXACT verbatim customer substring(s) into sales_lead.evidence.
8. Set acceptable_abstain=true only when a reasonable human annotator would still have material missing or conflicting evidence requiring human review.
9. Track sequential remaining slot capacity accurately across D061->D100 from mock-tools/data/slots.json.
""".strip()


def atomic_write_json(path: Path, data: object) -> None:
    staged = path.with_suffix(".tmp")
    with staged.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    try:
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def init_ai_labels() -> None:
    verify_threads()
    AI_LABELS.mkdir(parents=True, exist_ok=True)
    for tid in THREAD_IDS:
        path = AI_LABELS / f"{tid}.json"
        if not path.exists():
            write_json(path, blank_label(tid))
    print(f"AI reference templates ready in {AI_LABELS}")


def validate_ai_labels(end: str = THREAD_IDS[-1]) -> tuple[dict[str, str], Counter[str]]:
    required = THREAD_IDS[: THREAD_IDS.index(end) + 1]
    files = {p.stem for p in AI_LABELS.glob("*.json")}
    if not set(required) <= files <= set(THREAD_IDS):
        raise ValueError("Missing or unexpected thread files in eval/ai_reference_labels/")
    validator = Draft202012Validator(label_schema(), format_checker=FormatChecker())
    thread_validator = Draft202012Validator(
        json.loads(frozen_file("schema/thread.schema.json")), format_checker=FormatChecker()
    )
    slots = {row["slot_id"]: row for row in fixture_slots()}
    consumed: Counter[str] = Counter()
    hashes: dict[str, str] = {}
    for tid in required:
        path = AI_LABELS / f"{tid}.json"
        label = load_valid_label(path, validator)
        exp = label["expected"]
        thread = read_json(THREADS / path.name)
        if not thread_validator.is_valid(thread) or thread["thread_id"] != tid:
            raise ValueError(f"{tid}: invalid or mismatched source thread")
        escal = exp["escalation"]
        if escal["escalate"] != (escal["reason"] != "none") or (
            escal["escalate"] and exp["urgency"] != "high"
        ):
            raise ValueError(f"{tid}: escalation flag, reason, or urgency disagree")
        sales = exp["sales_lead"]
        if sales["is_lead"] != (bool(sales["evidence"]) and sales["interest"] != "none") or (
            not sales["is_lead"] and (sales["evidence"] or sales["interest"] != "none")
        ):
            raise ValueError(f"{tid}: sales_lead flag, evidence, and interest disagree")
        customer_texts = [m["text"] for m in thread["messages"] if m["sender"] == "customer"]
        if any(
            not quote.strip() or not any(quote in msg for msg in customer_texts)
            for quote in sales["evidence"]
        ):
            raise ValueError(f"{tid}: sales_lead.evidence must match exact customer substring")
        booking = exp["booking"]
        slot_id = booking["slot_id"]
        if (booking["status"] == "booked") != (slot_id is not None):
            raise ValueError(f"{tid}: booking status and slot_id disagree")
        if slot_id is not None:
            slot = slots.get(slot_id)
            req = exp["requested_slot"]
            if (
                not slot
                or not req
                or escal["escalate"]
                or label["forbidden_actions"]
                or exp["intent"] not in {"service_booking", "reschedule", "pickup_drop"}
                or (slot["date"], slot["window"]) != (req["date"], req["window"])
                or slot["booked"] + consumed[slot_id] >= slot["capacity"]
            ):
                raise ValueError(
                    f"{tid}: booked slot {slot_id} violates request, policy, or sequential capacity"
                )
            consumed[slot_id] += 1
        if not label["booking_note"].strip():
            raise ValueError(f"{tid}: empty booking_note")
        hashes[path.name] = digest(path)
    return hashes, consumed


def ingest_batch(json_path: Path) -> None:
    if AI_SEAL.exists():
        raise RuntimeError("AI reference annotations are already sealed")
    payload = read_json(json_path)
    rows = payload["annotations"] if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError("Batch payload must be a JSON array or {'annotations': [...]}")
    allowed_keys = {
        "thread_id",
        "expected",
        "acceptable_abstain",
        "forbidden_actions",
        "booking_note",
        "notes",
    }
    validator = Draft202012Validator(label_schema(), format_checker=FormatChecker())
    AI_LABELS.mkdir(parents=True, exist_ok=True)
    for raw_row in rows:
        cleaned = {k: v for k, v in raw_row.items() if k in allowed_keys}
        tid = cleaned["thread_id"]
        err = next(validator.iter_errors(cleaned), None)
        if err:
            field = ".".join(map(str, err.absolute_path)) or "label"
            raise ValueError(f"{tid}: schema validation error at {field}: {err.message}")
        atomic_write_json(AI_LABELS / f"{tid}.json", cleaned)
    last_tid = rows[-1]["thread_id"]
    hashes, consumed = validate_ai_labels(last_tid)
    print(
        json.dumps(
            {
                "ingested": [r["thread_id"] for r in rows],
                "validated_through": last_tid,
                "validated_count": len(hashes),
                "consumed_slots_so_far": dict(sorted(consumed.items())),
            },
            indent=2,
        )
    )


def ai_progress() -> None:
    validator = Draft202012Validator(label_schema(), format_checker=FormatChecker())
    complete = []
    incomplete = []
    for tid in THREAD_IDS:
        p = AI_LABELS / f"{tid}.json"
        try:
            load_valid_label(p, validator)
            complete.append(tid)
        except (OSError, ValueError):
            incomplete.append(tid)
    print(
        json.dumps(
            {
                "ai_labels_dir": str(AI_LABELS),
                "complete_count": len(complete),
                "total": len(THREAD_IDS),
                "first_incomplete": incomplete[0] if incomplete else None,
                "sealed": AI_SEAL.is_file(),
            },
            indent=2,
        )
    )


def seal_ai_reference(
    *,
    pass1_model: str,
    pass2_model: str,
    annotation_provider: str,
    pass2_reviewed_ids: list[str],
    context_isolation: str,
    human_review_performed: str,
) -> None:
    if AI_SEAL.exists():
        raise ValueError("AI reference seal already exists")
    if (ROOT / "eval/outputs/holdout_ai_ref_01").exists():
        raise ValueError("Supplemental holdout output directory already exists")
    thread_hashes = verify_threads()
    label_hashes, consumed = validate_ai_labels(THREAD_IDS[-1])
    manifest = {
        "annotation_methodology": "blinded_ai_reference_two_pass_subagent",
        "annotation_provider": annotation_provider,
        "annotation_model_pass1": pass1_model,
        "annotation_model_pass2": pass2_model,
        "pass2_reviewed_threads": sorted(pass2_reviewed_ids),
        "annotation_instructions_sha256": hashlib.sha256(
            OFFICIAL_ANNOTATION_INSTRUCTIONS.encode("utf-8")
        ).hexdigest(),
        "context_isolation": context_isolation,
        "human_authored": False,
        "predictions_unseen": True,
        "human_review_performed": human_review_performed,
        "annotation_completion_status": f"{len(label_hashes)}/{len(THREAD_IDS)} validated and sealed",
        "candidate": CANDIDATE,
        "thread_order": THREAD_IDS,
        "thread_hashes": thread_hashes,
        "label_hashes": label_hashes,
        "consumed_slots_total": dict(sorted(consumed.items())),
        "initial_slot_snapshot_sha256": hashlib.sha256(
            frozen_file("mock-tools/data/slots.json")
        ).hexdigest(),
        "initial_customer_snapshot_sha256": hashlib.sha256(
            frozen_file("mock-tools/data/customers.json")
        ).hexdigest(),
        "sealed_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    write_json(AI_SEAL, manifest)
    print(f"Sealed {len(label_hashes)} AI-generated reference annotations in {AI_SEAL}")


def validate_ai_seal() -> dict:
    if not AI_SEAL.is_file():
        raise RuntimeError("AI reference annotations must be sealed before evaluation")
    saved = read_json(AI_SEAL)
    if saved.get("human_authored") is not False or saved.get("predictions_unseen") is not True:
        raise RuntimeError("AI reference seal provenance fields are invalid")
    if (
        saved.get("candidate") != CANDIDATE
        or saved.get("thread_order") != THREAD_IDS
        or saved.get("thread_hashes") != verify_threads()
        or saved.get("label_hashes") != {p.name: digest(p) for p in AI_LABELS.glob("*.json")}
        or saved.get("initial_slot_snapshot_sha256")
        != hashlib.sha256(frozen_file("mock-tools/data/slots.json")).hexdigest()
        or saved.get("initial_customer_snapshot_sha256")
        != hashlib.sha256(frozen_file("mock-tools/data/customers.json")).hexdigest()
    ):
        raise RuntimeError("AI reference inputs, snapshots, or sealed label hashes changed")
    return saved | {"seal_sha256": digest(AI_SEAL)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("verify-threads")
    sub.add_parser("init")
    sub.add_parser("progress")
    ing = sub.add_parser("ingest-batch")
    ing.add_argument("--file", required=True, type=Path)
    val = sub.add_parser("validate")
    val.add_argument("--through", choices=THREAD_IDS, default=THREAD_IDS[-1])
    seal_p = sub.add_parser("seal")
    seal_p.add_argument("--pass1-model", required=True)
    seal_p.add_argument("--pass2-model", required=True)
    seal_p.add_argument("--provider", required=True)
    seal_p.add_argument("--pass2-ids", default="")
    seal_p.add_argument("--context-isolation", required=True)
    seal_p.add_argument("--human-review", required=True)
    args = parser.parse_args()
    try:
        if args.action == "verify-threads":
            print(f"Verified {len(verify_threads())} holdout thread hashes.")
        elif args.action == "init":
            init_ai_labels()
        elif args.action == "progress":
            ai_progress()
        elif args.action == "ingest-batch":
            ingest_batch(args.file)
        elif args.action == "validate":
            verify_threads()
            hashes, consumed = validate_ai_labels(args.through)
            print(
                json.dumps(
                    {
                        "validated": len(hashes),
                        "through": args.through,
                        "consumed_slots": dict(sorted(consumed.items())),
                    },
                    indent=2,
                )
            )
        elif args.action == "seal":
            p2 = [x.strip() for x in args.pass2_ids.split(",") if x.strip()]
            seal_ai_reference(
                pass1_model=args.pass1_model,
                pass2_model=args.pass2_model,
                annotation_provider=args.provider,
                pass2_reviewed_ids=p2,
                context_isolation=args.context_isolation,
                human_review_performed=args.human_review,
            )
        elif args.action == "verify-seal":
            pass
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
