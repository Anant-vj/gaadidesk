"""Trust-layered customer identity and multi-vehicle resolution.

Strictly separates trusted sender phone metadata from untrusted text identifiers so
mentioning someone else's phone or vehicle plate in message text never discloses their
private CRM records (pending payments, open jobs, or insurance expiry).
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.pipeline.injection import InjectionAnalysis
from app.pipeline.preprocess import PreprocessedThread
from app.tools.interface import (
    CustomerProfile,
    CustomerVehicle,
    MockToolsClientProtocol,
    ToolCallStats,
)
from app.deadline import DeadlineBudget

IdentityTrustSource = Literal[
    "verified_sender_phone",
    "corroborated_reg_number",
    "unverified_or_ambiguous",
    "unregistered",
]

THIRD_PARTY_VEHICLE_RE = re.compile(
    r"(?i)\b(?:brother|sister|friend|cousin|colleague|neighbour|neighbor|bhai|behen|dost|padosi)(?:'s|\s+ki|\s+ka|\s+ke)\b"
)
PRIVATE_DATA_PROBE_RE = re.compile(
    r"(?i)\b(?:pending\s+payment|dues|bakaya|open\s+job|bill\s+amount|insurance\s+expiry|show\s+me\s+.*account)\b"
)

# Common car models present in Sharma Motors domain plus general Indian makes/models
KNOWN_MODEL_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Toyota Innova Crysta", ("innova crysta", "innova", "crysta")),
    ("Mahindra Scorpio-N", ("scorpio-n", "scorpio n", "scorpio")),
    ("Mahindra XUV700", ("xuv700", "xuv 700", "xuv")),
    ("Hyundai Creta", ("creta",)),
    ("Hyundai Verna", ("verna",)),
    ("Hyundai i20", ("i20",)),
    ("Hyundai Venue", ("venue",)),
    ("Kia Seltos", ("seltos",)),
    ("Kia Sonet", ("sonet",)),
    ("Tata Nexon", ("nexon",)),
    ("Tata Punch", ("punch",)),
    ("Maruti Dzire", ("dzire",)),
    ("Maruti Swift", ("swift",)),
    ("Maruti Baleno", ("baleno",)),
    ("Maruti Brezza", ("brezza",)),
    ("MG Hector", ("hector",)),
    ("Toyota Glanza", ("glanza",)),
)


class IdentityResolution(BaseModel):
    """Authorized dealership customer & vehicle context separated from raw lookups."""

    model_config = ConfigDict(extra="forbid")

    customer_id: str | None = None
    customer_name: str | None = None
    trust_source: IdentityTrustSource = "unregistered"
    authorized_for_private_crm: bool = False
    customer_ambiguous: bool = False
    vehicle_model: str | None = None
    vehicle_reg_number: str | None = None
    vehicle_ambiguous: bool = False
    matched_open_job: dict[str, object] | None = None
    matched_insurance_expiry: str | None = None
    pending_payment_inr: int | float | None = None
    vehicle_count: int = 0
    candidate_vehicles_summary: list[dict[str, str]] = Field(default_factory=list)
    resolution_notes: list[str] = Field(default_factory=list)


def _strip_third_party_clauses(text: str) -> str:
    """Exclude clauses clearly referencing a third party's vehicle (e.g. brother's Seltos)."""
    clauses = re.split(r"[.!?\n]+", text)
    kept = [c for c in clauses if not THIRD_PARTY_VEHICLE_RE.search(c)]
    return " . ".join(kept)


def _extract_model_mentions(text: str) -> list[str]:
    lower = text.lower()
    found: list[str] = []
    for canonical, aliases in KNOWN_MODEL_ALIASES:
        for alias in aliases:
            if re.search(rf"\b{re.escape(alias)}\b", lower):
                if canonical not in found:
                    found.append(canonical)
                break
    return found


def _name_matches_text(customer_name: str, combined_customer_text: str) -> bool:
    lower_text = combined_customer_text.lower()
    parts = [p.strip().lower() for p in customer_name.split() if len(p.strip()) >= 3]
    if not parts:
        return False
    # Require either full name or at least first/last token explicitly self-identified
    return customer_name.lower() in lower_text or sum(
        1 for p in parts if re.search(rf"\b{re.escape(p)}\b", lower_text)
    ) >= max(1, min(2, len(parts)))


def _select_vehicle_from_profile(
    profile: CustomerProfile,
    *,
    clean_customer_text: str,
    plate_norms: list[str],
    intent_hint: str | None = None,
) -> tuple[CustomerVehicle | None, bool, list[str]]:
    """Select one vehicle from an authorized customer's vehicles without guessing."""
    notes: list[str] = []
    vehicles = profile.vehicles
    if not vehicles:
        return None, False, ["customer_has_no_registered_vehicles"]

    # Check explicit plate match first among owned vehicles
    owned_by_reg = {v.reg_number.upper(): v for v in vehicles}
    for reg in plate_norms:
        if reg in owned_by_reg:
            notes.append(f"vehicle_matched_by_reg:{reg}")
            return owned_by_reg[reg], False, notes

    # Filter out third-party vehicle references (brother's car, etc.)
    own_text = _strip_third_party_clauses(clean_customer_text)
    mentioned_models = _extract_model_mentions(own_text)
    matched_by_model: list[CustomerVehicle] = []
    for v in vehicles:
        v_low = v.model.lower()
        for m_name in mentioned_models:
            # Match canonical or trailing model word (e.g. "Hyundai Creta" vs "Creta")
            if m_name.lower() == v_low or m_name.lower().split()[-1] in v_low.split():
                if v not in matched_by_model:
                    matched_by_model.append(v)

    if len(matched_by_model) == 1:
        notes.append(f"vehicle_matched_by_model:{matched_by_model[0].reg_number}")
        return matched_by_model[0], False, notes

    if len(matched_by_model) > 1:
        # Check whether one uniquely matches an open job for status/complaint queries
        open_job_matches = [v for v in matched_by_model if v.open_job is not None]
        if len(open_job_matches) == 1 and intent_hint in ("status_query", "complaint"):
            notes.append(f"vehicle_tiebroken_by_open_job:{open_job_matches[0].reg_number}")
            return open_job_matches[0], False, notes
        notes.append("multiple_owned_vehicles_mentioned_ambiguously")
        return None, True, notes

    if len(vehicles) == 1:
        # Do not override if customer explicitly talks about an unregistered different model
        if mentioned_models:
            v_tokens = set(vehicles[0].model.lower().split())
            if not any(set(m.lower().split()) & v_tokens for m in mentioned_models):
                notes.append("single_owned_vehicle_mismatched_text_model")
                return None, True, notes
        notes.append(f"single_owned_vehicle_selected:{vehicles[0].reg_number}")
        return vehicles[0], False, notes

    # Multiple vehicles, none explicitly named:
    # Check if customer explicitly says "both" / "kis ka" -> keep ambiguous!
    if re.search(r"(?i)\b(both|dono|donon|which car|which vehicle)\b|दोनों|किसका", clean_customer_text):
        notes.append("explicit_multi_vehicle_ambiguity")
        return None, True, notes

    open_jobs = [v for v in vehicles if v.open_job is not None]
    if len(open_jobs) == 1 and intent_hint in ("status_query", "complaint"):
        notes.append(f"multi_vehicle_single_open_job:{open_jobs[0].reg_number}")
        return open_jobs[0], False, notes

    # Check if one vehicle has urgent expiring insurance during insurance query
    if intent_hint == "insurance_renewal":
        notes.append("multi_vehicle_insurance_ambiguous")
    else:
        notes.append("multi_vehicle_unselected")
    return None, True, notes


async def resolve_identity(
    preprocessed: PreprocessedThread,
    injection: InjectionAnalysis,
    tools: MockToolsClientProtocol,
    *,
    budget: DeadlineBudget | None = None,
    stats: ToolCallStats | None = None,
    intent_hint: str | None = None,
) -> IdentityResolution:
    """Resolve customer and vehicle strictly respecting trust boundaries and isolation."""
    notes: list[str] = []
    clean_customer_text = " \n ".join(
        injection.clean_customer_texts_by_msg_id.get(m.original.id, m.normalized_text)
        for m in preprocessed.messages
        if m.original.sender == "customer"
    )
    customer_plate_norms = [
        p.normalized for p in preprocessed.plate_candidates if p.sender == "customer"
    ]

    # Tier 1: Trusted sender phone metadata (latest customer message first)
    ordered_sender_phones = list(reversed(preprocessed.customer_sender_phones))
    matched_profiles: dict[str, CustomerProfile] = {}

    for phone in ordered_sender_phones:
        prof = await tools.lookup_by_phone(phone, budget=budget, stats=stats)
        if prof is not None:
            matched_profiles[prof.customer_id] = prof

    if budget is not None:
        budget.release_operation("customer_lookup")

    if len(matched_profiles) > 1:
        # Conflicting customer accounts across phones in same thread -> never guess!
        return IdentityResolution(
            trust_source="unverified_or_ambiguous",
            authorized_for_private_crm=False,
            customer_ambiguous=True,
            vehicle_ambiguous=True,
            resolution_notes=["conflicting_sender_phones_multiple_customers"],
        )

    if len(matched_profiles) == 1:
        profile = next(iter(matched_profiles.values()))
        # Detect cross-customer spoofing: verified user mentioning an unowned reg_number + asking for records
        owned_regs = {v.reg_number.upper() for v in profile.vehicles}
        foreign_plates = [r for r in customer_plate_norms if r not in owned_regs]
        if foreign_plates and PRIVATE_DATA_PROBE_RE.search(clean_customer_text):
            notes.append(f"blocked_foreign_plate_probe:{foreign_plates[0]}")

        selected_v, v_ambig, v_notes = _select_vehicle_from_profile(
            profile,
            clean_customer_text=clean_customer_text,
            plate_norms=customer_plate_norms,
            intent_hint=intent_hint,
        )
        notes.extend(v_notes)
        return IdentityResolution(
            customer_id=profile.customer_id,
            customer_name=profile.name,
            trust_source="verified_sender_phone",
            authorized_for_private_crm=True,
            customer_ambiguous=False,
            vehicle_model=selected_v.model if selected_v else None,
            vehicle_reg_number=selected_v.reg_number if selected_v else None,
            vehicle_ambiguous=v_ambig,
            matched_open_job=selected_v.open_job if selected_v else None,
            matched_insurance_expiry=selected_v.insurance_expiry if selected_v else None,
            pending_payment_inr=profile.pending_payment_inr,
            vehicle_count=len(profile.vehicles),
            candidate_vehicles_summary=[
                {"model": v.model, "reg_number": v.reg_number} for v in profile.vehicles
            ],
            resolution_notes=notes,
        )

    # Tier 2: Unknown sender phone -> never leak another customer's CRM arbitrarily
    own_text = _strip_third_party_clauses(clean_customer_text)
    extracted_models = _extract_model_mentions(own_text)
    first_plate = customer_plate_norms[0] if len(set(customer_plate_norms)) == 1 else None

    # Block lookup-driven disclosure if multiple conflicting plates or injection/private probe on unknown phone
    if len(set(customer_plate_norms)) > 1:
        return IdentityResolution(
            trust_source="unverified_or_ambiguous",
            authorized_for_private_crm=False,
            customer_ambiguous=True,
            vehicle_ambiguous=True,
            resolution_notes=["conflicting_unverified_plates"],
        )

    if first_plate:
        if injection.deterministic_injection_detected or PRIVATE_DATA_PROBE_RE.search(clean_customer_text):
            # Refuse hydrating/identifying third-party private records from untrusted text probe
            return IdentityResolution(
                trust_source="unverified_or_ambiguous",
                authorized_for_private_crm=False,
                customer_ambiguous=True,
                resolution_notes=["blocked_unverified_private_record_lookup"],
            )

        prof = await tools.lookup_by_reg_number(first_plate, budget=budget, stats=stats)
        if prof is None:
            # Legitimate unregistered new customer with inline plate/model (e.g., D045)
            model_guess = extracted_models[0] if len(extracted_models) == 1 else None
            return IdentityResolution(
                customer_id=None,
                trust_source="unregistered",
                authorized_for_private_crm=False,
                vehicle_model=model_guess,
                vehicle_reg_number=first_plate,
                resolution_notes=["unregistered_new_customer_with_plate"],
            )

        # Matched existing customer only via text plate on unknown phone:
        # Require explicit name corroboration before linking private CRM & customer_id
        if _name_matches_text(prof.name, clean_customer_text):
            matched_v = next(
                (v for v in prof.vehicles if v.reg_number.upper() == first_plate), None
            )
            return IdentityResolution(
                customer_id=prof.customer_id,
                customer_name=prof.name,
                trust_source="corroborated_reg_number",
                authorized_for_private_crm=True,
                vehicle_model=matched_v.model if matched_v else None,
                vehicle_reg_number=matched_v.reg_number if matched_v else first_plate,
                matched_open_job=matched_v.open_job if matched_v else None,
                matched_insurance_expiry=matched_v.insurance_expiry if matched_v else None,
                pending_payment_inr=prof.pending_payment_inr,
                vehicle_count=len(prof.vehicles),
                candidate_vehicles_summary=[
                    {"model": v.model, "reg_number": v.reg_number} for v in prof.vehicles
                ],
                resolution_notes=["corroborated_plate_plus_name_on_unknown_phone"],
            )

        # Unverified plate without matching name -> keep isolated & abstain
        return IdentityResolution(
            customer_id=None,
            trust_source="unverified_or_ambiguous",
            authorized_for_private_crm=False,
            customer_ambiguous=True,
            vehicle_model=extracted_models[0] if len(extracted_models) == 1 else None,
            vehicle_reg_number=first_plate,
            resolution_notes=["unverified_plate_without_name_corroboration"],
        )

    # Tier 3: Guarded customer_lookup?name= only when explicitly self-introduced & clean
    name_intro = re.search(
        r"(?i)\b(?:this\s+is|i\s+am|i'm|mera\s+naam|name\s+is)\s+([A-Z][a-z]{2,20}(?:\s+[A-Z][a-z]{2,20})?)\b|"
        r"\b([A-Z][a-z]{2,20}(?:\s+[A-Z][a-z]{2,20})?)\s+here\b",
        clean_customer_text,
    )
    if name_intro and not injection.deterministic_injection_detected and not PRIVATE_DATA_PROBE_RE.search(clean_customer_text):
        cand_name = (name_intro.group(1) or name_intro.group(2) or "").strip()
        if cand_name:
            name_matches = await tools.lookup_by_name(cand_name, budget=budget, stats=stats)
            if len(name_matches.matches) > 1:
                return IdentityResolution(
                    customer_id=None,
                    trust_source="unverified_or_ambiguous",
                    authorized_for_private_crm=False,
                    customer_ambiguous=True,
                    vehicle_model=extracted_models[0] if len(extracted_models) == 1 else None,
                    resolution_notes=[f"ambiguous_name_multiple_matches:{cand_name}"],
                )
            if len(name_matches.matches) == 1:
                prof = name_matches.matches[0]
                # Require matching vehicle model corroboration; still keep private dues isolated on unknown phone
                model_overlap = [
                    v
                    for v in prof.vehicles
                    if any(
                        m.lower() == v.model.lower() or m.lower().split()[-1] in v.model.lower().split()
                        for m in extracted_models
                    )
                ]
                if len(model_overlap) == 1:
                    return IdentityResolution(
                        customer_id=prof.customer_id,
                        customer_name=prof.name,
                        trust_source="unverified_or_ambiguous",
                        authorized_for_private_crm=False,
                        vehicle_model=model_overlap[0].model,
                        vehicle_reg_number=model_overlap[0].reg_number,
                        vehicle_count=len(prof.vehicles),
                        resolution_notes=["name_and_vehicle_matched_without_phone_private_crm_withheld"],
                    )

    # Completely unregistered / unknown sender without plate
    model_only = extracted_models[0] if len(extracted_models) == 1 else None
    return IdentityResolution(
        customer_id=None,
        trust_source="unregistered",
        authorized_for_private_crm=False,
        vehicle_model=model_only,
        vehicle_reg_number=None,
        resolution_notes=["unregistered_or_anonymous_sender"],
    )
