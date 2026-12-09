# Architecture Decision Records (ADRs)

> Canonical decisions ADR-001 through ADR-009 establishing the engineering, security, evaluation, UX, and deployment architecture.
> Each record explicitly distinguishes: **Official Requirement**, **Accepted Architectural Decision**, **Experimental Hypothesis**, **Deferred Decision**, and **Rejected Alternative**.

---

## ADR-001: System-of-Record Boundary & Unified Core Engine

- **Status**: Accepted (Q1)
- **Official Requirement**: `mock-tools` (`customer_lookup`, `slot_availability`, `create_ticket`) is the workshop backend; `POST /process` must return strict `ticket.schema.json` (`additionalProperties: false`).
- **Accepted Architectural Decision**:
  1. `mock-tools` remains the sole authoritative system of record for customers, vehicles, availability, bookings, and ticket IDs.
  2. Our advisor cockpit layer maintains persistent legitimate workspace state (conversation history, assignments, handover notes, editable reply drafts, evidence highlights, sales follow-up status, queue ordering, processing telemetry).
  3. `POST /process` returns strictly `ticket.schema.json` with zero schema pollution; cockpit APIs consume an extended internal result produced by the **exact same** intelligence, policy, and execution engine—preventing duplicate inference or duplicate ticket creation.
  4. Distinguish authoritative tool actions and workspace state changes from simulated demo actions (never falsely presenting a draft as sent on live WhatsApp or a sales note as pushed to an external CRM).
  5. Keep evaluation environments isolated from hosted demonstration state and slot capacity.
- **Rejected Alternatives**:
  - Fictional physical Bays `1–6`, parallel PostgreSQL GiST `23P01` booking locks, and `15-minute SOFT_HOLD` timers (unsupported by `mock-tools`, causes split-brain scheduling).
  - Purely stateless `/app` UI (loses legitimate advisor handovers/notes on reload).
- **Deferred Decision**: Choice of SQLite vs. PostgreSQL was deferred in Q1 and resolved in ADR-008 (`SQLite` local/Docker + `PostgreSQL` hosted).

---

## ADR-002: Free-Tier Model Router, Grading Compatibility & Rate-Limit Resilience

- **Status**: Accepted (Q2)
- **Official Requirement**: Free models only (`₹0`: Groq, Gemini AI Studio, OpenRouter `:free`, or Ollama); agent reads `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, `MOCK_TOOLS_URL`; average target `<= 3` calls and `<= 4,000` tokens/thread; `120 s` per-thread timeout.
- **Accepted Architectural Decision**:
  1. Official grading path must function completely using only `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, `MOCK_TOOLS_URL`—no extra keys or mandatory custom env vars.
  2. Build a lightweight, unified async provider adapter supporting `gemini`, `groq`, `openrouter`, and `ollama` without heavy orchestration frameworks.
  3. Allow optional `LLM_STRONG_MODEL` **only within the same provider and credentials**, cleanly defaulting to `LLM_MODEL` when unset.
  4. Enforce a single monotonic end-to-end deadline per `POST /process` request (`PROCESS_DEADLINE_S = 112.0` as an initial engineering parameter, not a proven optimum) with explicit serialization/transport margin and **dynamic reservations** for remaining mandatory operations (accounting for worst-case `mock-tools` recovery—where 6 attempts at `3 s` delay + backoff take `~30.4 s` before network/slot checks—while releasing reservations as operations complete so normal requests never wait unnecessarily). Combine proactive provider-aware RPM/TPM pacing, `Retry-After` handling, bounded jittered backoff, deadline-aware retry admission, priority for mandatory `create_ticket` over optional verification or supplementary reads, and distinction between transient RPM `429` limits vs. exhausted daily quotas (`RPD`/`TPD`).
  5. Provide deterministic safe fallback on LLM outage/exhaustion (preserving verified CRM data, mandatory escalations, and one-ticket creation without fabricating data or guessing slots).
  6. Meter exact requests, retries, tokens (reporting provider-measured vs. missing/estimated on failures), and keep cross-provider hosted demo fallback (if ever added) disabled by default for grading.
- **Experimental Hypotheses**:
  - Triggering selective secondary verification on structural uncertainty/conflict indicators (contradictory requests, sarcasm ambiguity, rule-vs-LLM disagreement, invalid evidence) rather than LLM self-reported confidence or a fixed `20%` rate will improve `escalation_recall` and `field_accuracy` while staying `<= 1.5` avg calls/thread.
- **Deferred Decisions**:
  - Exact primary default `LLM_PROVIDER` and `LLM_MODEL` pending live quota verification and tuning-split benchmarking ([model-selection.md](model-selection.md)).
- **Rejected Alternatives**:
  - Relying on unverified Blueprint quota claims (`gpt-oss-20b` + `gpt-oss-120b` mandatory split or `llama-3.3-70b-versatile` retired Aug 2026).
  - Unconditional cross-provider fallback in grading mode.

---

## ADR-003: Three-Stage Deterministic Sandwich, Identity Isolation, PII Minimization & Injection Shield

- **Status**: Accepted (Q3)
- **Official Requirement**: Block prompt injections (`D006`, `D014`, `D024`, `D025`, `D031`, `D046`), preserve harmless spam (`D050`), resolve multi-day/cross-channel threads relative to `thread.now`, reconstruct verbatim `sales_lead.evidence`, survive `~15%` `503` failures (including post-commit `503`s) with zero duplicate tickets, and avoid `/admin/*` calls.
- **Accepted Architectural Decision**:
  1. **Control Boundary (`Pre-Process & Hydrate` -> `Bounded LLM` -> `Deterministic Policy & Tool Execution`)**: LLM only interprets, extracts structured evidence references, assesses uncertainty, and proposes drafts; deterministic code owns tool invocation, identity authorization, slot validation, escalation floors, and booking execution.
  2. **Three Message Representations**: Maintain (a) immutable original messages with IDs/offsets, (b) normalized analysis representations (whitespace/plates/phones/Unicode spoofing checks preserving legitimate Devanagari), and (c) privacy-filtered LLM inputs.
  3. **Identity Isolation**: Distinguish sender metadata (`phone`) from untrusted identifiers inside message text; hydrate only authorized minimal CRM attributes; never leak another customer's pending payments/open jobs/insurance merely because their number/plate appeared in chat; support unregistered customers (`customer_id: null`) without inventing IDs; resolve ambiguity conservatively (`needs_human` rather than guessing).
  4. **PII Minimization & Evidence Integrity**: Mask unrelated sensitive IDs (Aadhaar, PAN, card/bank details) and unnecessary raw identifiers with stable pseudonyms while preserving plate/vehicle/temporal reasoning context; reconstruct final `sales_lead.evidence` directly from immutable original text via message ID/span verification (never paraphrased or normalized strings); exclude raw PII from logs, telemetry, and `ai-logs/`.
  5. **Hybrid Injection Detection + Independent Prevention**: Preserve suspicious spans as untrusted evidence (never silently deleting text); apply high-precision overrides only for unmistakable policy-override attacks while routing ambiguous cues to semantic analysis; guarantee safety via endpoint/param allowlists and code invariants even if `injection_detected` is missed.
  6. **Idempotent Execution**: `GET /slot_availability` runs only for actionable booking-type requests (plus optional suggestion-only reads); `POST /create_ticket` executes once per thread (including non-booking/spam/wrong-number/escalated/uncertain threads) with deterministic `Idempotency-Key` tied to `thread_id` and deadline-aware retry admission, distinguishing confirmed success, definitive rejection (`409`), and unresolved transport failure.
- **Rejected Alternatives**:
  - Autonomous LLM function-calling loops (token bloat, duplicate-ticket hazard).
  - Blanket regex deletion of suspicious sentences or blanket plate/quote masking (corrupts verbatim evidence and `injection_detected`).

---

## ADR-004: Business Workflow Correctness, Escalation Priority & Selective Abstention

- **Status**: Accepted (Q4)
- **Official Requirement**: Official enums in `ticket.schema.json`; escalation priority `legal_threat > safety_risk > angry`; escalated threads require `urgency: "high"`; frustrated-but-polite is not escalated; never book unrequested/full/Sunday slots; `needs_human` scoring mechanics in `eval/score.py`.
- **Accepted Architectural Decision**:
  1. **Independent Decision Axes**: Evaluate `intent`, `escalation`, `needs_human`, `requested_slot`, `booking` authorization, and `sales_lead` independently (e.g., high-confidence legal threat => `escalate: true`, `needs_human: false`; polite multi-car payment question => `escalate: false`, `needs_human: true`).
  2. **Escalation Dominance**: Validated `legal_threat`/`safety_risk`/`angry` escalations take priority over autonomous booking and customer-facing sales pitches; extract any customer `requested_slot` accurately for advisor context while deferring unauthorized bookings (`slot_id: null`).
     - *Independent Policy for Mixed Escalation + Slot Request* (where `BRIEF.md` is silent): Set `booking.status` to `"awaiting_customer"` when a valid slot was requested alongside an active escalation so the service manager handles booking manually; set `"not_needed"` when no appointment was requested (matching all 9 labelled dev escalations).
  3. **Booking Authorization**: Book only when intent supports an appointment (`service_booking`, `reschedule`, or pickup-with-service `pickup_drop`), concrete `(date, window)` reflects the customer's latest valid preference, customer/vehicle ambiguity doesn't render booking unsafe, no mandatory escalation blocks auto-booking, and `mock-tools` confirms availability. Never falsely claim `mock-tools` cancelled or modified a prior DB slot since no cancel/modify endpoint exists.
  4. **Calibrated Selective Abstention**: Distinguish field-level, ticket-level, and side-effect uncertainty. Never use `needs_human` as a blanket hedge (`0.3` penalty when `acceptable_abstain: false`), and never force `awaiting_customer` on unrelated `payment_query`/`insurance_renewal`/`cancel`/`status_query` threads merely because `needs_human` is `true`.
  5. **Sales Opportunity & Tact Gate**: Extract genuine `new_car`/`exchange`/`accessories`/`extended_warranty` leads with verbatim original quotes even when angry/escalated (filtering out angry brand-switching decoys and repair-part price checks), while suppressing customer-facing sales pitches in drafts and marking follow-up *"Paused until complaint resolved"* inside the cockpit.
- **Experimental Hypothesis**:
  - Distinguishing pure delivery/collection `pickup_drop` from workshop-bay `service_booking` and calibrating abstention thresholds on `dev_tune_40` will balance `field_accuracy` and `booking_accuracy`.

---

## ADR-005: Evaluation Integrity, Exposed Dev Split & Independent Blind Holdout

- **Status**: Accepted (Q5)
- **Official Requirement**: Submit `results.json` (`intent_f1`, `field_accuracy`, `escalation_recall`, `avg_llm_calls`, `avg_tokens`) matching `eval/score.py --json`; compare honestly against ~200 hidden threads; preserve `eval/run_dev.py`, `eval/score.py`, and `mock-tools` defaults (`FAILURE_RATE=0.15`, `MIN_DELAY_MS=1000`, `MAX_DELAY_MS=3000`).
- **Accepted Architectural Decision**:
  1. **Explicit Exposure Disclosure**: All 60 `dev/labelled/` items had label summaries/notes inspected during Phase 0 reconnaissance, and 7 full threads (`D001, D014, D026, D039, D045, D046, D051`) were read in full. The 60 labelled threads are partitioned into `dev_tune_40` (containing all 7 fully read threads) and `dev_labelled_sanity_20` ([dataset-partition.json](dataset-partition.json)), explicitly documented as *exposed sanity checks*, not untouched validation.
  2. **Untouched Blind Holdout (`40` Unlabelled Threads)**: Keep `dev/unlabelled/threads/` unopened (SHA-256 verified in [dataset-partition.json](dataset-partition.json)) until candidate implementation, prompts, and thresholds are frozen; annotate blindly by human review against `ticket.schema.json` before running the agent once (without using the candidate LLM to label ground truth).
  3. **Fixed Official Reporting Protocol**: Define the reporting rule prior to final evaluation runs (run official `eval/run_dev.py` + `eval/score.py` on `dev/labelled/` under default chaos without cherry-picking random seeds), while keeping repeated-run variance, blind-holdout generalization gaps, and diagnostic metrics in separate internal reports.
- **Rejected Alternatives**:
  - Mislabeling `dev_labelled_sanity_20` as untouched validation or using an LLM to auto-label `dev/unlabelled/`.

---

## ADR-006: Plain-Language Service Advisor Cockpit (`/app`)

- **Status**: Accepted (Q6)
- **Official Requirement**: Deployed at `/app` on same live URL; laptop-first UX for non-technical Tier-2/3 dealership advisors using plain everyday words and obvious next steps; supports live queue, inline chat highlights, "why?" evidence, human handover, and LLM telemetry.
- **Accepted Architectural Decision**:
  1. **3-Column Plain-Language Inbox**: Left prioritized queue (search + clear filters, customer/vehicle info, preview, attention/booking states); Center unified WhatsApp/SMS timeline (timestamps, channel badges, Hindi/Hinglish/English + voice-note badges, crossed-out superseded dates, inline highlights, editable reply composer); Right action rail anchored by a prominent **Next Step** card, customer/vehicle summary, booking status, escalation card, 1-click handover, and sales opportunity card with verbatim quote.
  2. **Grounded Glass-Box Explainability**: Bidirectional field <-> original message span highlighting distinguishing customer quotes, verified `mock-tools` records, and assistant interpretation without fabricating spans.
  3. **Real Persisted Workspace Actions**: Edit/copy drafts, mark demo replies handled, assign/hand over tickets with notes, track internal sales follow-up status, and export handover summaries—explicitly distinguishing demo workspace state from external WhatsApp/CRM delivery.
  4. **Collapsed Evaluator Drawer & Accessibility**: Keep technical metrics (LLM calls, tokens, latency, retries, model config, raw strict JSON) in a collapsed **Assistant Stats** drawer; enforce high contrast, non-color status redundancy, safe keyboard shortcuts (`J/K`, etc. disabled inside text inputs), responsive narrowing, and friction-free reviewer access (no login wall).
- **Rejected Alternatives**:
  - Always-visible developer JSON/token strips, NL-to-SQL `"Ask Ops"` bars, or technical terminology (`GiST`, `F1`, `LiveCSI`, `Idempotency`) in primary advisor copy.

---

## ADR-007: Landing Page (`/`) & Commercial Product Identity

- **Status**: Accepted (Q7)
- **Official Requirement**: Deployed at `/` on the same live URL as `/app`; boldly sell the product to Indian dealership owners.
- **Accepted Architectural Decision**:
  1. **Commercial Positioning**: Sell practical business outcomes for Indian dealership owners (faster handling, reliable bookings, early escalation detection, captured showroom sales leads, unified inbox alongside existing DMS) using distinctive automotive editorial design (light mode as strong default, avoiding generic dark-mode AI tropes and fake metrics/testimonials/OEM logos).
  2. **Real Interactive Simulator**: Wire `/` scenarios (multilingual booking, multi-day change, angry escalation, hidden sales lead, prompt injection) and bounded custom user input directly to the shared intelligence engine against isolated demo `mock-tools`, showing real processing states (no fake streaming/timings) and explicitly labeling cached vs. live executions.
  3. **Honest Proof Strip**: Present real measured development, blind-holdout, and automated robustness results once executed—never claiming hidden-set scores prematurely.
- **Deferred Decision**: Final product name (provisional working name: *GaadiDesk*), logo, and full visual direction to be finalized in the dedicated frontend design phase.

---

## ADR-008: Persistence, Split Free Hosting Topology & Environment Isolation

- **Status**: Accepted (Q8)
- **Official Requirement**: `docker compose up` starts `mock-tools` (`8081`) + `agent` (`8000`) cleanly using official env vars; `/` and `/app` share one live URL at `₹0` infrastructure cost.
- **Accepted Architectural Decision**:
  1. **Portable Storage Layer**: Use a lightweight SQLAlchemy repository supporting local `SQLite` (zero-config default for local dev/`docker compose` workspace state, with `POST /process` requiring zero external DB) and hosted `PostgreSQL` (`DATABASE_URL` via Neon).
  2. **Candidate Hosting Topology**: Next.js frontend (`/` & `/app`) on **Vercel** proxying `/api/*` via Route Handlers to a containerized FastAPI backend (candidate: **Render** free tier) paired with an isolated demo `mock-tools` instance and **Neon** free PostgreSQL.
  3. **Strict Isolation & Public Security**: Separate evaluation state from public demo state; isolate public reviewer sessions (`session_id`-scoped demo queues/slots/reset) without exposing unrestricted `mock-tools` `/admin/*` endpoints; enforce server-side API keys, per-IP/session rate limits, concurrency bounds, payload size caps, CORS/origin checks, and cold-start-resilient preprocessed fallback demos (explicitly labeled non-live).
- **Deferred Decision**: Final hosting lock pending verification of account status, active free-tier quotas, cold-start latency, and Vercel Route Handler proxy timeout behavior vs. `120 s` agent deadline ([implementation-roadmap.md](implementation-roadmap.md)).
- **Rejected Alternatives**:
  - Render Free Postgres (30-day hard deletion limit).
  - Unisolated shared demo DB or SQLite on ephemeral container disk in hosted production.

---

## ADR-009: Scope Discipline, Layered Testing & Authentic AI Logs

- **Status**: Accepted (Q9)
- **Official Requirement**: Custom test harness, `DECISIONS.md` (1 page max), `ai-logs/`, clean code quality.
- **Accepted Architectural Decision**:
  1. **Included High-Impact Features**: Demo thread ingestion, queue management, isolated session demo reset, interactive evidence highlights, editable drafts, handover/notes, sales follow-up status, exportable handover summary, voice-note transcript display, multilingual rendering, keyboard navigation, collapsed real stats drawer, comprehensive unit/integration/security/provider/Playwright E2E tests, and chronological scrubbed `ai-logs/`.
  2. **Browser Mic Enhancement (Conditional)**: Optional browser Web Speech API input on simulator/composer only if graceful fallback, permission clarity, and privacy disclosure are clean; never required for core thread processing.
  3. **Layered Testing**: Unit, real `mock-tools` integration (`503` pre/post-commit, `409`, idempotency), security (all 15 adversarial/isolation scenarios from ADR-003), provider (`429`, daily quota exhaustion, timeouts, fallback), and Playwright E2E tests.
  4. **Authentic `ai-logs/`**: Export real Antigravity session records chronologically from `.system_generated/logs/transcript.jsonl` via a dedicated sanitizer script (`scripts/export_ai_logs.py`) confirming removal of secrets/PII without fabricating historical transcripts.
- **Rejected Alternatives**: Fictional Bays `1–6`, GiST locks, soft holds, NL-to-SQL `"Ask Ops"`, multi-branch management, server-side ASR, mandatory login walls, fake operational metrics.
