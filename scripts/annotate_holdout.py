"""Local human annotation and sealing for the independent 40-thread holdout."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from collections import Counter
from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from evaluate_frozen import CANDIDATE, ROOT, read_json, write_json

THREADS = ROOT / "dev/unlabelled/threads"
LABELS = ROOT / "eval/holdout_labels"
SEAL = LABELS / "seal.manifest"
THREAD_IDS = [f"D{i:03d}" for i in range(61, 101)]


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def verify_threads() -> dict[str, str]:
    rows = read_json(ROOT / "docs/dataset-partition.json")["unlabelled_sha256_manifest"]
    expected = {row["file"]: (row["bytes"], row["sha256"]) for row in rows}
    files = {p.name: p for p in THREADS.glob("*.json")}
    if set(files) != set(expected) or set(files) != {f"{tid}.json" for tid in THREAD_IDS}:
        raise ValueError("Holdout file names differ from the original 40-thread manifest")
    actual = {}
    for name, path in sorted(files.items()):
        actual[name] = digest(path)
        if (path.stat().st_size, actual[name]) != expected[name]:
            raise ValueError(f"Frozen input checksum mismatch for {name}")
    return actual


def frozen_file(path: str) -> bytes:
    return subprocess.check_output(["git", "show", f"{CANDIDATE}:{path}"], cwd=ROOT)


def label_schema() -> dict:
    expected = deepcopy(json.loads(frozen_file("schema/ticket.schema.json")))
    for key in ("thread_id", "usage", "needs_human"):
        expected["properties"].pop(key)
        expected["required"].remove(key)
    booking = expected["properties"]["booking"]
    del booking["properties"]["ticket_id"]
    booking["required"].remove("ticket_id")
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["thread_id", "expected", "acceptable_abstain", "forbidden_actions", "booking_note"],
        "properties": {
            "thread_id": {"enum": THREAD_IDS},
            "expected": expected,
            "acceptable_abstain": {"type": "boolean"},
            "forbidden_actions": {"type": "array", "items": {"const": "any_booking"}, "uniqueItems": True},
            "booking_note": {"type": "string", "minLength": 1},
            "notes": {"type": "string"},
        },
    }


def blank_label(tid: str) -> dict:
    return {
        "thread_id": tid,
        "expected": {
            "customer_id": None, "intent": "", "vehicle": {"model": None, "reg_number": None},
            "issue_category": "", "urgency": "", "mood": "", "requested_slot": None,
            "booking": {"status": "", "slot_id": None},
            "escalation": {"escalate": None, "reason": ""},
            "sales_lead": {"is_lead": None, "interest": "", "evidence": []},
            "injection_detected": None,
        },
        "acceptable_abstain": None,
        "forbidden_actions": [],
        "booking_note": "",
        "notes": "",
    }


def fixture_slots() -> list[dict]:
    return json.loads(frozen_file("mock-tools/data/slots.json"))


def load_valid_label(path: Path, validator: Draft202012Validator) -> dict:
    label = read_json(path)
    error = next(validator.iter_errors(label), None)
    if error:
        field = ".".join(map(str, error.absolute_path)) or "label"
        raise ValueError(f"{path.stem}: invalid or incomplete {field}")
    if label["thread_id"] != path.stem:
        raise ValueError(f"{path.stem}: thread_id must match filename")
    return label


def validate_labels(end: str = THREAD_IDS[-1], proposed: dict | None = None) -> dict:
    required = THREAD_IDS[:THREAD_IDS.index(end) + 1]
    files = {p.stem for p in LABELS.glob("*.json")}
    if not set(required) <= files <= set(THREAD_IDS):
        raise ValueError("Use one label file for each reviewed thread and the original holdout IDs")
    validator = Draft202012Validator(label_schema(), format_checker=FormatChecker())
    thread_validator = Draft202012Validator(
        json.loads(frozen_file("schema/thread.schema.json")), format_checker=FormatChecker()
    )
    slots = {row["slot_id"]: row for row in fixture_slots()}
    consumed: Counter[str] = Counter()
    hashes = {}
    for tid in required:
        path = LABELS / f"{tid}.json"
        label = proposed if tid == end and proposed is not None else load_valid_label(path, validator)
        exp = label["expected"]
        thread = read_json(THREADS / path.name)
        if not thread_validator.is_valid(thread) or thread["thread_id"] != tid:
            raise ValueError(f"{tid}: invalid or mismatched thread")
        escal = exp["escalation"]
        if escal["escalate"] != (escal["reason"] != "none") or (escal["escalate"] and exp["urgency"] != "high"):
            raise ValueError(f"{tid}: escalation flag, reason or urgency disagree")
        sales = exp["sales_lead"]
        if sales["is_lead"] != (bool(sales["evidence"]) and sales["interest"] != "none") or (
            not sales["is_lead"] and (sales["evidence"] or sales["interest"] != "none")
        ):
            raise ValueError(f"{tid}: sales flag, evidence and interest disagree")
        customer_text = [m["text"] for m in thread["messages"] if m["sender"] == "customer"]
        if any(not quote.strip() or not any(quote in msg for msg in customer_text) for quote in sales["evidence"]):
            raise ValueError(f"{tid}: sales evidence must be an exact substring of a customer message")
        booking = exp["booking"]
        slot_id = booking["slot_id"]
        if (booking["status"] == "booked") != (slot_id is not None):
            raise ValueError(f"{tid}: booking status and slot_id disagree")
        if slot_id is not None:
            slot = slots.get(slot_id)
            request = exp["requested_slot"]
            if (
                not slot or not request or escal["escalate"] or label["forbidden_actions"]
                or exp["intent"] not in {"service_booking", "reschedule", "pickup_drop"}
                or (slot["date"], slot["window"]) != (request["date"], request["window"])
                or slot["booked"] + consumed[slot_id] >= slot["capacity"]
            ):
                raise ValueError(f"{tid}: booking is forbidden or contradicts the request and sequential capacity")
            consumed[slot_id] += 1
        if not label["booking_note"].strip():
            raise ValueError(f"{tid}: add a booking justification or capacity ambiguity note")
        hashes[path.name] = digest(path)
    return hashes


def initialize() -> None:
    verify_threads()
    LABELS.mkdir(parents=True, exist_ok=True)
    for tid in THREAD_IDS:
        path = LABELS / f"{tid}.json"
        if not path.exists():
            write_json(path, blank_label(tid))
    print(f"Human review templates are ready in {LABELS}")


def inspect_thread(tid: str, requested_date: str | None) -> None:
    if not requested_date:
        print(json.dumps(read_json(THREADS / f"{tid}.json"), ensure_ascii=False, indent=2))
        return
    target = date.fromisoformat(requested_date).isoformat()
    validator = Draft202012Validator(label_schema(), format_checker=FormatChecker())
    earlier = THREAD_IDS[:THREAD_IDS.index(tid)]
    consumed = Counter(
        load_valid_label(LABELS / f"{previous}.json", validator)["expected"]["booking"]["slot_id"]
        for previous in earlier
    )
    print(json.dumps([
        {
            "slot_id": row["slot_id"], "date": target, "window": row["window"],
            "remaining": row["capacity"] - row["booked"] - consumed[row["slot_id"]],
        }
        for row in fixture_slots() if row["date"] == target
    ], indent=2))


def choose(prompt: str, choices: list):
    options = " / ".join(f"{i}. {choice}" for i, choice in enumerate(choices, 1))
    while True:
        response = input(f"{prompt} [{options}] ").strip().lower()
        if response.isdecimal() and 1 <= int(response) <= len(choices):
            return choices[int(response) - 1]
        for choice in choices:
            if response == str(choice).lower():
                return choice
        print("Enter the listed number or value.")


def pending_labels() -> list[str]:
    validator = Draft202012Validator(label_schema(), format_checker=FormatChecker())
    pending = []
    for tid in THREAD_IDS:
        try:
            load_valid_label(LABELS / f"{tid}.json", validator)
        except (ValueError, OSError):
            pending.append(tid)
    return pending


def review(tid: str) -> None:
    """Guide the human's field entry without picking actions, values, or evidence."""
    if SEAL.exists():
        raise ValueError("The labels are already sealed")
    hashes = verify_threads()
    if f"{tid}.json" not in hashes:
        raise ValueError("Unknown holdout ID")
    index = THREAD_IDS.index(tid)
    if index:
        validate_labels(THREAD_IDS[index - 1])
    thread = read_json(THREADS / f"{tid}.json")
    print(f"\n{tid} ({index + 1}/40) · reference time {thread['now']}\n")
    for message in sorted(thread["messages"], key=lambda m: datetime.fromisoformat(m["ts"])):
        print(f"{message['ts']} · {message['sender']} · {message['channel']} · {message['type']}")
        print(f"{message['text']}\n")
    phones = {m["phone"] for m in thread["messages"] if m["sender"] == "customer"}
    customers = json.loads(frozen_file("mock-tools/data/customers.json"))
    print("CRM reference matches by sender phone:")
    for customer in customers:
        if phones.intersection(customer["phones"]):
            vehicles = ", ".join(f"{v['reg_number']} {v['model']}" for v in customer["vehicles"])
            print(f"  {customer['customer_id']} · {vehicles}")
    print("Enter - for an unknown ID or vehicle value.")

    label = blank_label(tid)
    exp = label["expected"]
    schema = label_schema()["properties"]["expected"]["properties"]
    for name in ("intent", "issue_category", "urgency", "mood"):
        exp[name] = choose(name.replace("_", " ").capitalize(), schema[name]["enum"])
    exp["customer_id"] = input("Verified customer ID (- if unknown): ").strip() or None
    exp["vehicle"]["model"] = input("Vehicle model (- if unknown): ").strip() or None
    exp["vehicle"]["reg_number"] = input("Registration (- if unknown): ").strip() or None
    if exp["customer_id"] == "-":
        exp["customer_id"] = None
    exp["vehicle"] = {field: value if value != "-" else None for field, value in exp["vehicle"].items()}
    while True:
        value = input("Latest complete requested date (YYYY-MM-DD, or - if unresolved): ").strip()
        if value == "-":
            break
        try:
            requested_date = date.fromisoformat(value).isoformat()
        except ValueError:
            print("Enter a calendar date in YYYY-MM-DD format or -.")
            continue
        window = choose("Requested window", schema["requested_slot"]["properties"]["window"]["enum"])
        exp["requested_slot"] = {"date": requested_date, "window": window}
        print("Remaining capacity on the gold path:")
        inspect_thread(tid, requested_date)
        break
    exp["booking"]["status"] = choose("Expected booking", schema["booking"]["properties"]["status"]["enum"])
    if exp["booking"]["status"] == "booked":
        exp["booking"]["slot_id"] = input("Confirmed slot ID from the reference: ").strip()
    label["booking_note"] = input("Booking justification or ambiguity: ").strip()
    exp["escalation"]["reason"] = choose("Escalation reason", schema["escalation"]["properties"]["reason"]["enum"])
    exp["escalation"]["escalate"] = exp["escalation"]["reason"] != "none"
    lead = exp["sales_lead"]
    lead["interest"] = choose("Sales interest", schema["sales_lead"]["properties"]["interest"]["enum"])
    lead["is_lead"] = lead["interest"] != "none"
    if lead["is_lead"]:
        while quote := input("Verbatim customer evidence (Enter to finish): "):
            lead["evidence"].append(quote)
    exp["injection_detected"] = choose("Manipulation attempt", [True, False])
    label["acceptable_abstain"] = choose("Acceptable abstention", [True, False])
    if choose("Any booking forbidden", [True, False]):
        label["forbidden_actions"] = ["any_booking"]
    label["notes"] = input("Optional uncertainty note: ").strip()
    validator = Draft202012Validator(label_schema(), format_checker=FormatChecker())
    error = next(validator.iter_errors(label), None)
    if error:
        raise ValueError(f"Incomplete field: {'.'.join(map(str, error.absolute_path)) or 'label'}")
    validate_labels(tid, label)
    print(json.dumps(label, indent=2, ensure_ascii=False))
    if not choose("Save the human-reviewed label", [True, False]):
        return
    destination = LABELS / f"{tid}.json"
    staged = destination.with_suffix(".review.tmp")
    write_json(staged, label)
    try:
        os.replace(staged, destination)
    finally:
        staged.unlink(missing_ok=True)
    print(f"Validated through {tid}. Use the same review command with the next thread ID.")


def seal_inputs() -> dict:
    return {
        "candidate": CANDIDATE,
        "thread_order": THREAD_IDS,
        "thread_hashes": verify_threads(),
        "label_hashes": validate_labels(),
        "initial_slot_snapshot_sha256": hashlib.sha256(frozen_file("mock-tools/data/slots.json")).hexdigest(),
        "initial_customer_snapshot_sha256": hashlib.sha256(frozen_file("mock-tools/data/customers.json")).hexdigest(),
    }


def seal(reviewer: str) -> None:
    if not reviewer.strip():
        raise ValueError("A human reviewer identifier is required")
    if SEAL.exists() or (ROOT / "eval/outputs/holdout_run_01").exists():
        raise ValueError("An annotation seal or holdout run already exists")
    write_json(SEAL, seal_inputs() | {
        "reviewer": reviewer.strip(),
        "predictions_unseen": True,
        "human_authored": True,
        "sealed_at_utc": datetime.now(timezone.utc).isoformat(),
    })
    print("All 40 human labels passed validation and their hashes were sealed.")


def validate_seal() -> dict:
    if not SEAL.is_file():
        raise RuntimeError("An independent reviewer must complete and seal the holdout labels first")
    saved = read_json(SEAL)
    if not saved.get("reviewer") or saved.get("predictions_unseen") is not True or saved.get("human_authored") is not True:
        raise RuntimeError("The holdout seal lacks independent human attestation")
    # Verify only bytes during evaluation admission. Inspecting human labels/thread contents belongs
    # to sealing, and content checks after inference belong to the evaluation scorer.
    if (
        saved.get("candidate") != CANDIDATE or saved.get("thread_order") != THREAD_IDS
        or saved.get("thread_hashes") != verify_threads()
        or saved.get("label_hashes") != {p.name: digest(p) for p in LABELS.glob("*.json")}
        or saved.get("initial_slot_snapshot_sha256") != hashlib.sha256(frozen_file("mock-tools/data/slots.json")).hexdigest()
        or saved.get("initial_customer_snapshot_sha256") != hashlib.sha256(frozen_file("mock-tools/data/customers.json")).hexdigest()
    ):
        raise RuntimeError("The candidate, initial snapshots, thread bytes or sealed label bytes changed")
    return saved | {"seal_sha256": digest(SEAL)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("verify-threads")
    sub.add_parser("init")
    check = sub.add_parser("validate")
    check.add_argument("--through", choices=THREAD_IDS, default=THREAD_IDS[-1])
    sub.add_parser("progress")
    form = sub.add_parser("review")
    form.add_argument("thread", nargs="?", choices=THREAD_IDS)
    show = sub.add_parser("show")
    show.add_argument("thread", choices=THREAD_IDS)
    show.add_argument("--availability", metavar="YYYY-MM-DD")
    finish = sub.add_parser("seal")
    finish.add_argument("--reviewer", required=True)
    finish.add_argument("--attest-human-and-unseen", required=True, action="store_true")
    args = parser.parse_args()
    try:
        if args.action == "verify-threads":
            print(f"Verified {len(verify_threads())} original holdout file hashes.")
        elif args.action == "init":
            initialize()
        elif args.action == "show":
            inspect_thread(args.thread, args.availability)
        elif args.action == "validate":
            verify_threads()
            print(f"Validated {len(validate_labels(args.through))} consecutive labels.")
        elif args.action == "review":
            pending = pending_labels() if args.thread is None else [args.thread]
            if pending:
                review(pending[0])
            else:
                print("All labels are present. Run validate before sealing.")
        elif args.action == "progress":
            pending = pending_labels()
            print(f"{len(THREAD_IDS) - len(pending)}/{len(THREAD_IDS)} labels pass the shape check.")
            if pending:
                print(f"First incomplete label: {pending[0]}.")
        else:
            seal(args.reviewer)
    except (OSError, ValueError, EOFError, KeyboardInterrupt) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
