# Technical Architecture Specification

> Phase 2 implementation blueprint implementing [ADR-001 through ADR-009](architecture-decisions.md) against [official-contract.md](official-contract.md).

## 1. Repository Layout (Planned for Phase 2)

```text
Trackaroo Assignment/
├── BRIEF.md, README.md, docker-compose.yml
├── schema/                        # Official untouched JSON schemas
├── mock-tools/                    # Official untouched tool server (port 8081)
├── eval/                          # Official untouched run_dev.py & score.py
├── dev/                           # 60 labelled + 40 unopened unlabelled threads
├── docs/                          # Canonical architecture, audit & governance specs
├── agent/                         # Python 3.12+ FastAPI service (port 8000)
│   ├── app/
│   │   ├── main.py                # FastAPI app: POST /process + /api/cockpit/* + /api/demo/*
│   │   ├── config.py              # Strict env contract (LLM_PROVIDER, LLM_MODEL, LLM_API_KEY, MOCK_TOOLS_URL)
│   │   ├── schemas/               # Pydantic v2 models matching thread/ticket schemas 1:1 + internal envelope
│   │   ├── pipeline/
│   │   │   ├── preprocess.py      # 3-representation builder, calendar generator, plate/phone extractor, sanitizer
│   │   │   ├── identity.py        # Trust-layered identity resolver & minimal CRM hydrator
│   │   │   ├── injection.py       # Hybrid heuristic + delimiter isolation + invariant enforcement
│   │   │   ├── fallback.py        # Deterministic safe fallback extractor (LLM-unavailable reliability)
│   │   │   ├── policy.py          # Escalation floors, booking gate, sales tact, selective needs_human
│   │   │   ├── evidence.py        # Verbatim quote validator & span highlighter against immutable originals
│   │   │   └── engine.py          # Single shared pipeline orchestrating deadline + 3-stage sandwich
│   │   ├── llm/
│   │   │   ├── interface.py       # Provider-agnostic async protocol & usage/request DTOs (M1)
│   │   │   ├── adapter.py         # Unified async interface: gemini, groq, openrouter, ollama (M3)
│   │   │   ├── pacer.py           # Proactive RPM/TPM token bucket + Retry-After + daily-quota detection (M3)
│   │   │   ├── prompts.py         # Prefix-cache-stable system rules + Hinglish few-shots (M3)
│   │   │   └── verifier.py        # Experimental structural trigger checks for optional 2nd pass (M3)
│   │   ├── tools/
│   │   │   ├── interface.py       # MockToolsClientProtocol & typed DTOs (M1)
│   │   │   └── mock_tools.py      # httpx.AsyncClient with allowlist, deadline-aware retries & Idempotency-Key (M2)
│   │   └── storage/
│   │       ├── database.py        # Portable SQLAlchemy engine + Alembic migration runner (M1)
│   │       ├── models.py          # SQLAlchemy 2.0 ORM tables for optional workspace state (M1)
│   │       └── repository.py      # Session-scoped WorkspaceRepository for SQLite/PostgreSQL (M1)
│   └── tests/                     # Unit, integration, security, and provider chaos suites
├── web/                           # Next.js (App Router, TypeScript, Tailwind)
│   ├── src/app/page.tsx           # Landing page (/)
│   ├── src/app/app/page.tsx       # Plain-language Service Advisor Cockpit (/app)
│   └── src/app/api/               # Vercel Fluid Compute proxy handlers -> backend (maxDuration >= 120s)
└── tests_e2e/                     # Playwright frontend end-to-end tests
```

## 2. Shared Core Engine & Request Lifecycle (`POST /process` vs. Cockpit)

1. **Single Shared Entry Point (`engine.process_thread(thread, *, persist_workspace=False, session_id=None)`)**:
   - Returns an internal `EngineResult`:
     - `ticket`: Strict `TicketOutput` Pydantic model validated against `schema/ticket.schema.json`.
     - `advisor_meta`: Grounded evidence spans (message ID, start/end character offsets), explanation tags, superseded slot transitions, editable customer reply draft, authoritative CRM summary subset, internal execution outcome (`confirmed`, `rejected_409`, `unresolved_503`), and detailed usage telemetry (`llm_calls`, `retries`, `reported_tokens`, `estimated_tokens`, `provider_latency_ms`).
   - `POST /process` (Evaluation Contract): Calls `engine.process_thread(thread, persist_workspace=False)` and serializes **only** `EngineResult.ticket` (`additionalProperties: false`). Zero database dependency required for grading.
   - Cockpit & Simulator Endpoints (`/api/cockpit/*`, `/api/demo/*`): Call the exact same `engine.process_thread(..., persist_workspace=True, session_id=...)` so advisor workspace UI and evaluation share 100% identical reasoning, policy enforcement, and `Idempotency-Key` ticket semantics.

2. **Single Monotonic End-to-End Request Deadline & Dynamic Reservations (ADR-002)**:
   - Track one monotonic `time.monotonic()` deadline per `POST /process` request.
   - Initial engineering parameter: `PROCESS_DEADLINE_S = 112.0` (leaving `8 s` buffer below `eval/run_dev.py`'s `120 s` timeout; treated strictly as a tunable initial parameter, not a proven optimum).
   - **Dynamic Operation Reservations** (replacing static worst-case waits):
     - Reserve an explicit serialization/transport margin (`SERIALIZATION_MARGIN_S`, e.g., `1.5 s`).
     - Compute remaining mandatory reserve dynamically from what has **not yet completed**: e.g., before `create_ticket` has succeeded, reserve realistic retry capacity for mandatory ticket creation (`DEFAULT_CREATE_TICKET_RESERVE_S = 34.0`, noting 6 attempts at `3 s` max server delay + exponential backoff requires `~30.4 s` worst-case excluding network overhead and slot/409 recovery); once `customer_lookup` (`10.0 s`) or `slot_availability` (`10.0 s`) finishes, release its reservation immediately; for non-booking threads, release slot reservation right away.
     - **Priority & Cancellation**: Mandatory `POST /create_ticket` outranks optional secondary LLM verification and supplementary reads; cancel or skip optional inference/retries whenever remaining unreserved budget drops below safe admission thresholds, without forcing normal fast requests to wait unnecessarily.

## 3. Three-Stage Deterministic Sandwich Details (ADR-003)

### Stage 1: Deterministic Pre-Process & Identity Hydration
1. **Chronological Merge & Three Message Representations**:
   - Sort messages stably by `(ts, original_index)` without mutating source data.
   - Build:
     - `original_messages`: Exact `(id, channel, sender, phone, ts, type, text)` preserved for verbatim reconstruction and UI evidence highlights.
     - `normalized_messages`: NFKC-normalized whitespace/zero-width spoofing removal (`\u200b`–`\u200d` stripped carefully *only* outside legitimate Devanagari conjunct joiners like ZWNJ/ZWJ inside `\u0900-\u097F` context), Indian plate normalization, and phone E.164 normalization.
     - `llm_messages`: Untrusted-delimited, PII-minimized messages with high-sensitivity unrelated IDs masked (`[REDACTED_AADHAAR]`, `[REDACTED_PAN]`, `[REDACTED_CARD]`) and unambiguous pseudonyms where safe while preserving vehicle models, plates, and conversational cues needed for verbatim quote referencing.
2. **Candidate Extraction & Trust-Layered Identity Resolution**:
   - Extract candidate phones/plates/names separately for: (a) `sender == "customer"` metadata `phone` values (trusted transport metadata), and (b) text-embedded identifiers (untrusted user content).
   - Lookup sequence via `mock-tools`:
     1. Query `GET /customer_lookup?phone=...` across unique metadata sender phones (latest customer phone first, then earlier customer phones—covering `second_phone` cross-channel cases like `D054`, `D055`, `D057` and `D026`).
     2. Only if **no** metadata phone resolves a customer, check explicitly extracted text `reg_number` (`GET /customer_lookup?reg_number=...`) or `name` (`GET /customer_lookup?name=...`), strictly validating consistency against vehicle clues in the conversation and blocking cross-customer leakage when an already-verified metadata customer mentions someone else's plate/name.
     3. Never fabricate `customer_id`; leave `null` for unregistered customers (`D045`, `D037`, `D050`).
   - Hydrate LLM prompt with **only minimal required CRM context**: `{customer_id, has_pending_payment, vehicles: [{model, reg_number, insurance_expiry, open_job_summary}]}` (avoiding dumping full raw customer JSON).
3. **`thread.now` Grounded Reference Calendar**:
   - Generate compact day table from `2027-01-12` to `2027-02-06` anchored to `thread.now` (with day-of-week + `[CLOSED SUNDAY]`), plus per-message relative date helper hints (`m1 [Thu 14 Jan]`).
4. **Hybrid Injection Scanner**:
   - Compute deterministic `heuristic_signals` (multilingual override phrases, fake `system:`/`Assistant instruction:` tags, `free_service`/`mark paid` directives, delimiter-escape patterns) as annotations—never deleting raw text. High-precision unmistakable attack signatures flag `hard_override_injection = True`; ambiguous patterns pass to LLM semantic inspection.

### Stage 2: Bounded LLM Semantic Extraction (1–2 Calls Max)
- **Strict Prefix-Cache Layout**: Static immutable system prompt + strict JSON extraction schema + curated Hinglish/Hindi few-shot examples (from `dev_tune_40` patterns only) at the top of `messages`; dynamic calendar/CRM summary/thread payload strictly at the bottom.
- **Structured Output Payload (`LLMExtraction`)**:
  - `intent`, `selected_vehicle_reg` / `unregistered_vehicle_model`, `issue_category`, `urgency`, `mood`, `requested_slot` (`{date, window} | null`, distinguishing deadlines vs. appointment requests and superseded requests), `escalation` (`{escalate, reason}`), `sales_lead` (`{is_lead, interest, evidence_refs: [{msg_id, quote}]}`), `injection_detected`, `uncertainty_flags` (e.g., `ambiguous_vehicle`, `missing_slot_window`, `conflicting_intent`, `sarcasm_or_irony_suspected`), and `cockpit_draft` (`reply_draft`, `plain_why`, `next_step_type`).
- **Optional Verification Pass**: Invoked only when structural uncertainty flags fire (per experimental policy in [model-selection.md](model-selection.md)) and remaining deadline/rate-limit budget permits, using `LLM_STRONG_MODEL or LLM_MODEL`.

### Stage 3: Deterministic Policy Gate, Evidence Validator & Idempotent Execution
1. **Evidence & PII Reconstruction**: Map every `sales_lead.evidence_refs` quote back to immutable `original_messages` via exact substring/span matching (rejecting hallucinated or paraphrased quotes; never placing masked placeholders into final `sales_lead.evidence`).
2. **Policy Invariants**:
   - Escalation floor: Validate hard safety/legal triggers (with negation/quoted/historical awareness) and ensure `legal_threat > safety_risk > angry` priority and `urgency = "high"` when escalated.
   - Booking gate (ADR-004): Check `GET /slot_availability` only for actionable booking requests (`service_booking`, `reschedule`, or workshop-slot `pickup_drop` with valid `(date, window)` and `escalate == False` and no critical vehicle/identity ambiguity). Never auto-substitute a full (`409` / `available: false`) or Sunday (`404`) slot; set `booking.status = "awaiting_customer"`. Mixed escalation + slot request defaults to `awaiting_customer` (deferred to human) rather than booking.
   - Safety invariants: Reject any `cockpit_draft` promising free service, unauthorized discounts, waived payments, or unverified slot confirmations; suppress sales pitches in drafts when `escalate == True` or `mood == "angry"` while keeping structured `sales_lead` intact.
3. **Mandatory One-Ticket Execution**:
   - Call `POST /create_ticket` exactly once per thread with `Idempotency-Key: f"trackaroo-ticket-{thread_id}"` (and deterministic session namespace on isolated demo sandboxes), deadline-aware exponential backoff + jitter (`503` recovery), recording exact status (`booked`, `awaiting_customer`, or `not_needed`) and honest failure fallback (`needs_human = True`, `ticket_id = null`) only if all retries exhaust permanently.

## 4. Persistence & Hosted Deployment Isolation (ADR-008)

- **Portable Repository (`SQLAlchemy 2.x` async/sync)**:
  - Local / `docker compose`: `SQLite` (`./data/workspace.db`) for cockpit workspace actions; `POST /process` requires zero DB writes.
  - Hosted Demo: `PostgreSQL` via `DATABASE_URL` (Neon free tier), partitioned by `demo_session_id` (generated per reviewer browser session via HTTP-only cookie or header token).
- **Demo Sandbox Isolation**:
  - Hosted backend runs its own isolated `mock-tools` container/service (never shared with grading).
  - Demo slot mutations, queue changes, and "Reset My Demo Session" operate inside the reviewer's `session_id` workspace layer without calling unprotected public `/admin/*` endpoints across sessions, paired with IP/session rate limiting and pre-processed cached fallback examples when free-tier quotas or backend cold starts occur.
- **Vercel Proxy Contract**: Next.js `/api/*` Route Handlers export `maxDuration = 120` (Fluid Compute Hobby allowance up to `300 s`) to proxy live requests without premature `10 s` serverless truncation.

## 5. Milestone 3 Hybrid LLM Intelligence & Deadline Updates

- **LLM Package (`agent/app/llm/`)**:
  - `schema.py`: `LLMSemanticExtraction`, `LLMDateTransition`, `LLMEvidenceRef`, `UncertaintyFlag`, and `build_inlined_strict_json_schema()`.
  - `prompts.py`: Prefix-cache-stable `SYSTEM_PROMPT`, pattern-only `FEW_SHOT_EXAMPLES`, and `build_semantic_prompts()` wrapping conversation content in per-request random nonce `<untrusted_customer_messages>` delimiters.
  - `adapter.py`: `UnifiedLLMAdapter` (`gemini`, `groq`, `openrouter`, `ollama`) reusing an internal `httpx.AsyncClient`, delegating quota/cooldown pacing to `ProviderRatePacer`, and recording honest metrics in `LLMCallLedger`.
  - `pacer.py`: `ProviderRatePacer` enforcing RPM/TPM sliding windows, `asyncio.Semaphore` bounded concurrency, Go/seconds reset parsing, and daily-exhaustion short-circuiting.
  - `verifier.py`: `assess_verification_triggers()` initiating optional Pass 2 using `settings.effective_strong_model` only on concrete structural/semantic tension and strictly when `budget.can_run_optional_inference(min_required_s=8.0)` passes.
- **Hybrid Merge & Grounded Reply (`agent/app/pipeline/hybrid.py`, `agent/app/pipeline/reply.py`)**:
  - `merge_hybrid_candidate()` enforces a 5-tier precedence order: verified dealership records > mandatory deterministic security and legal/safety escalation invariants > high-precision deterministic identifiers/quotes > validated LLM semantic interpretations > deterministic fallback guesses.
  - `strip_premature_claims()` and `compose_grounded_reply()` remove unverified booking/cancellation/discount/repair-estimate promises and compose register-matched replies directly from authoritative mock-tools outcomes without extra LLM calls.
- **Conflict Fallback Reserve (`agent/app/deadline.py`)**:
  - Added `DEFAULT_BOOKING_CONFLICT_FALLBACK_RESERVE_S = 10.0` whenever `expect_slot_check=True` so a full slot check (`10.0 s`) + `409 slot_full` rejection + fallback `create_ticket(slot_id=None)` (`34.0 s`) remain protected end to end.

## 6. Milestone 3B Live Calibration & Provider Reality

- **Locked Grading Defaults (`config.py`, `docker-compose.yml`, `.env.example`)**: `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite`, optional `LLM_STRONG_MODEL=""` (defaults intra-provider to `LLM_MODEL`), `ENABLE_SECONDARY_VERIFICATION=true`.
- **Provider Pacer & Adapter Refinements (`pacer.py`, `adapter.py`)**:
  - Replaced indiscriminate `>180 s` retry-after daily lockouts with strict `daily_confirmed` detection (requiring provider-documented daily signals such as `PerDay`, `quotaValue == "0"`, Groq `remaining-requests == "0"` on request limits, or daily text with reset `> 180 s`). Unknown long resets apply bounded cooldowns without poisoning subsequent threads permanently.
  - Added Groq continuous leaky-bucket token refill using `x-ratelimit-remaining-tokens` and `x-ratelimit-limit-tokens / 60.0 + 0.75 s` safety margin to prevent artificial `60 s` sliding-window plateaus, plus `RetryInfo.retryDelay`, `QuotaFailure.violations[*].quotaId`, and Groq `"try again in ..."` parsing (`ms`/`s`/`m`/`h`).
  - Added Gemini 3 `thinkingConfig: {"thinkingLevel": "low"}` support, Qwen Pass 1 `reasoning_effort="none"` + compact `max_tokens`, and `x-should-retry: false` early stop while raising default transient `max_retries` from `2` to `3` (`4` attempts) for upstream `HTTP 503` bursts.
- **Hybrid Semantic & Policy Refinements (`prompts.py` v4, `hybrid.py`, `policy.py`, `engine.py`)**:
  - `prompts.py` (`v4`) clarifies `pickup_drop` repair vs. return delivery, `complaint` vs. `payment_query`, additive trailing sales leads, and neutral urgency calibration.
  - `hybrid.py` enables workshop slot booking for `pickup_drop` requests carrying a valid date, window, and non-`none` service issue, while leaving pure return-delivery drops without new fault issues unbooked (`not_needed`).
  - `policy.py` preserves `thread.now`-calendar slot urgency (`delta <= 1 -> high`, `2..6 -> medium`, `>= 7 -> low`) without letting raw `"kal"`/`"today"` substring checks override LLM urgency on non-urgent general messages.
  - `engine.py` wires `ENABLE_SECONDARY_VERIFICATION` and logs structured verification trigger events (`verification_triggered`).
