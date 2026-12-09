# Product Context

> Commercial vision, target personas, and positioning derived from [official-contract.md](official-contract.md) and ADRs in [architecture-decisions.md](architecture-decisions.md).

## 1. Product Vision & Working Identity

- **Provisional Working Name**: *GaadiDesk* (**Deferred Decision** — final product name, logo, and visual identity to be finalized during the dedicated frontend design phase; ADR-007).
- **Attribution Rule**: Presented strictly as an independent prototype built for the Trackaroo AI Engineer Intern Round 2 assignment—never as officially owned, endorsed, or launched by Trackaroo.
- **Commercial Positioning (Accepted Architectural Decision)**: A unified WhatsApp and SMS service-desk layer sitting alongside a dealership's existing DMS/workshop tools (`mock-tools` as authoritative CRM/slot backend), built for real Indian multi-brand dealerships (anchored on the assignment's `Sharma Motors Service, Bengaluru` domain).

## 2. Target Users & Value Proposition

### Primary Cockpit User (`/app`): Tier-2/3 Dealership Service Advisor
- **Profile**: Non-technical front-desk service advisor operating all day on a laptop in a bright workshop environment, switching rapidly between vehicle handovers, customer calls, and chat queues.
- **Core Needs**:
  - Zero technical/AI jargon on the primary screen (no tokens, schemas, F1 scores, or prompt-injection mechanics in main workflow copy).
  - Unmistakable **Next Step** action per thread (`Call Now`, `Confirm Slot`, `Check Which Car`, `Review Reply`, `Slot Booked`).
  - Plain-language explanation of *why* a case was flagged, linked directly to highlighted words inside the customer's Hindi/Hinglish/English thread.
  - Fast human handover, editable draft replies, and clear separation of authoritative bookings vs. simulated demo actions.

### Primary Landing Page Audience (`/`): Indian Automotive Dealership Owners & Service Managers
- **Commercial Pain Solved**: 300+ daily WhatsApp/SMS inquiries across staff devices causing missed bookings, slow escalation of angry/safety complaints, manual copy-paste errors, and overlooked new-car/exchange/warranty/accessory buyers.
- **Honest Claims Policy (ADR-007)**: Communicate workflow value clearly without inventing revenue numbers, adoption counts, fake testimonials, OEM logos, or unverified hidden-set guarantees.

## 3. Truthfulness & Operational Boundary (ADR-001)

- `mock-tools` is the sole booking/customer system of record.
- Advisor workspace interactions (handover notes, assignments, editable reply drafts, sales follow-up status, queue filters) are real, persisted application state—but are explicitly labeled so reviewers never mistake a local draft or sales flag for live WhatsApp delivery or external CRM sync.
- Previously cached demo runs on `/` and `/app` are clearly marked cached rather than falsely represented as fresh slot bookings.

## 4. Open / Deferred Product Decisions

- **Deferred — Primary Model Lock**: Final `LLM_PROVIDER` + `LLM_MODEL` choice awaits live quota inspection and tuning-split benchmarking ([model-selection.md](model-selection.md)).
- **Deferred — Final Brand & Visual System**: Product name, typography, color system, and visual identity will be finalized during the frontend design phase.
- **Deferred — Blind Holdout Annotation**: The 40 unopened threads in `dev/unlabelled/threads/` await manual blind annotation before holdout execution ([evaluation-plan.md](evaluation-plan.md)).
