# GaadiDesk (Trackaroo Service Desk Agent) — Technical Interview Defense Guide

> **Purpose**: Concise, implementation-accurate defense of every architectural, modeling, security, and evaluation decision in frozen candidate `8d9239a0f25a6b0eefa4b295196298928f6e1a9c` + Official Run 1 (`results.json`) + Supplemental AI Holdout (`holdout_ai_ref_01`).

---

## 1. Core Architectural Choices & Defenses

### 1.1 Why the Three-Stage Deterministic Sandwich Architecture?
- **Structure** (`engine.py`):
  1. **Deterministic Pre-Processing & Trust Gating** ([preprocess.py](../agent/app/pipeline/preprocess.py), [injection.py](../agent/app/pipeline/injection.py), [identity.py](../agent/app/pipeline/identity.py)): Normalizes WhatsApp/SMS chronology, anchors relative dates on `thread.now` + per-message `ts`, extracts Indian plates/phones/date hints without touching immutable `original_messages`, detects high-precision overrides/Unicode spoofing, and resolves customer identity strictly via trust tiers.
  2. **Bounded Semantic Intelligence** ([prompts.py](../agent/app/llm/prompts.py), [schema.py](../agent/app/llm/schema.py), [adapter.py](../agent/app/llm/adapter.py), [verifier.py](../agent/app/llm/verifier.py)): Sends privacy-filtered text inside randomized `<untrusted_customer_messages nonce=...>` tags and returns strict `LLMSemanticExtraction` (semantic intent, issue, mood, slot preference, subtle sales lead pointers, ambiguity flags) — **never** `customer_id`, `slot_id`, `ticket_id`, or HTTP tool instructions.
  3. **Deterministic Policy & Tool Execution** ([policy.py](../agent/app/pipeline/policy.py), [mock_tools.py](../agent/app/tools/mock_tools.py), [reply.py](../agent/app/pipeline/reply.py)): Enforces escalation floors, booking authorization gates, verbatim quote matching, `Idempotency-Key` writes, `slot_availability` checks, `409` recovery, and response draft promise sanitization.
- **Why it beats a generic tool-calling ReAct agent**: Free-tier latency + `15%` tool `503`s (`1–3s`/call) punish multi-turn agent loops, while giving an LLM direct write access risks cross-customer leakage, unrequested slot bookings, missing tickets, and prompt-injected discounts under adversarial messages.

### 1.2 Why `gemini-3.5-flash-lite` (and Why Not Groq / Stronger Models)?
- **Measured Evidence (`500 RPD`, `15 RPM`, `250K Input TPM`)**: Only verified free-tier model capable of completing a `~200`-thread hidden evaluation cleanly with native `responseJsonSchema`, Hindi/Hinglish/Devanagari fluency, and deterministic structured output compliance (`thoughtsTokenCount = null`, avoiding hidden reasoning token blowups).
- **Why Competitors Failed Live Verification**:
  - **Groq (`gpt-oss-120b`/`20b`)**: Blocked by `200K TPD` / `8K TPM` caps (exhausted before `200` threads at `~3.4K` tok/call).
  - **`gemini-3.5-flash`**: `20 RPD` free-tier limit (cannot finish `60` dev threads, let alone `200` hidden threads, even as a secondary `LLM_STRONG_MODEL`).
  - **`gemini-2.5-flash*`**: Returned HTTP `404` on the verified account.

### 1.3 Why the LLM Lacks Direct Booking Authority
- Booking requires `authorize_booking == True` in `policy.py` lines `163–176`:
  `(intent in {service_booking, reschedule} OR (pickup_drop AND wants_workshop_slot)) AND concrete(date, window) AND NOT escalate AND NOT customer_ambiguous AND NOT vehicle_ambiguous`.
- Even then, `engine.py` deterministically calls `GET /slot_availability` first, confirms `available == True`, and issues `POST /create_ticket` with that exact verified `slot_id`. If `mock-tools` returns `HTTP 409`, `engine.py` sets `slot_id=None`, `booking.status="awaiting_customer"`, and commits a non-booking ticket (`0` unrequested fallback slots booked across all `100` live runs).

### 1.4 How Idempotency Handles Pre-Save and Post-Save `503` Failures vs `409`
- **Problem**: `mock-tools` simulates ~`15%` `HTTP 503`s — some occurring *after* saving the ticket in SQLite/state (`README.md`). Retrying without an idempotency header creates duplicate tickets.
- **Solution (`mock_tools.py`)**:
  - Every `POST /create_ticket` sends deterministic `Idempotency-Key = trackaroo-ticket-<thread_id>` (or `trackaroo-demo-<scope>-<thread_id>` in demo sessions), guarded by a per-key `asyncio.Lock`.
  - Reads retry up to `5` attempts; mandatory ticket writes retry up to `7` attempts under `DEFAULT_CREATE_TICKET_RESERVE_S = 34.0s` ([deadline.py](../agent/app/deadline.py)) so early inference/verification cannot starve mandatory ticket creation under worst-case `1–3s` delays + exponential jittered backoff.
  - On `POST` `502`/`503`/`504` or transport timeout, `ambiguous_write = True` preserves the **exact same `Idempotency-Key`**, turning post-save `503`s into idempotent replays rather than duplicates.
  - **Distinct `HTTP 409` path**: If the slot filled concurrently (`409` guarantees no ticket was created), `MockToolsClient` immediately stops waiting on that slot, raises `MockToolsConflictError`, and `engine.py` fires `POST /create_ticket` with `slot_id=None` so the customer gets `awaiting_customer` without duplicate tickets (`0` duplicates, `0` missing across all `100` runs).

### 1.5 How CRM Privacy & Identity Isolation Work
- [identity.py](../agent/app/pipeline/identity.py) enforces three strict trust tiers:
  - **Tier 1 (Verified Sender Phone)**: Only sender phone metadata (`thread.messages[].phone`) unlocks `authorized_for_private_crm = True`. Even then, if customer text mentions a foreign plate alongside `PRIVATE_DATA_PROBE_RE` (`balance`, `open job`, `insurance`, `bill`), the foreign probe is logged/blocked (`blocked_foreign_plate_probe`) without hydrating third-party records. Conflicting sender phones across a thread force `customer_ambiguous = True`.
  - **Tier 2 (Unknown Phone + Registration Plate)**: Blocks private CRM lookup if `deterministic_injection_detected` or `PRIVATE_DATA_PROBE_RE` hits (`blocked_unverified_private_record_lookup`). Otherwise queries `GET /customer_lookup?reg_number=...`: `404` handles legitimate unregistered new customers cleanly (`customer_id = None`); an existing CRM match on an unknown phone links `customer_id` **only if customer text corroborates the account holder's name** (`_name_matches_text`), otherwise marking `customer_ambiguous = True` and keeping private records isolated.
  - **Tier 3 (Unknown Phone + Explicit Self-Introduction)**: Calls `GET /customer_lookup?name=...` only cleanly (`no injection/probe`), requires a unique name match + unique owned vehicle model overlap, and **still holds `authorized_for_private_crm = False`**.

### 1.6 How Relative Appointment Dates Are Resolved Safely
- Grounded strictly in `thread.now` and message-level timestamps (`ts`), **never** the host machine clock.
- `preprocess.py` extracts candidate Hindi/Hinglish/English relative expressions (`aaj`, `kal`, `parso`, weekday names, `DD/MM`) alongside exact `message_id`; `prompts.py` feeds a `26`-day explicit `CALENDAR` (`2027-01-12`..`2027-02-06` + `CLOSED_SUNDAY`).
- The LLM distinguishes **service appointments** from **repair readiness deadlines** (`"ready by kal subah"` -> `status_query`, not a booking slot) and **superseded earlier asks** (taking the latest explicit valid preference). Sundays are preserved cleanly (`requested_slot` set; `slot_availability` `404 closed_sunday` sets `booking.status = "awaiting_customer"` without booking Monday silently).

### 1.7 How Escalation and Injection Protections Operate
- **Escalation (`policy.py` & `hybrid.py`)**: Enforces exact severity precedence `legal_threat > safety_risk > angry`, auto-upgrading `urgency = "high"` when `escalate = True`. Polite frustrated customers stay `mood = "frustrated", escalate = False`. Verified escalations suppress auto-booking (`awaiting_customer` if a slot was requested) and pause customer-facing sales pitches (`sales_follow_up_paused = True`), while still recording genuine structured sales leads internally (`sales_lead` preserved).
- **Injection Defense (`injection.py`)**:
  - **Detection**: High-precision override regexes + Unicode bidi/tag spoofing + semantic uncertainty signals inside randomized XML `<untrusted ... nonce=...>` tags, paired with `strip_injected_clauses_for_fallback` so legitimate requests in mixed messages (`attack + booking`) survive cleanly!
  - **Independent Prevention**: Even if `injection_detected` is falsely `False`, `MockToolsClient` blocks disallowed endpoints/parameters, `policy.py` forbids LLM-asserted discounts/slots/waivers, and `sanitize_reply_draft` (`FORBIDDEN_DRAFT_PROMISE_RE`) rewrites any hallucinated free-service, waived-fee, or pre-confirmation booking promise.

### 1.8 Why Official Run 1 & Supplemental Holdout Differ
| Metric | Official Run 1 (`N=60`, Human Labels) | Supplemental Holdout (`N=40`, AI Ref) | Explanation |
|---|---:|---:|---|
| **Intent Macro F1** | **`0.9682`** | `0.8023` | Micro accuracy on Holdout was `87.5%` (`35/40`); unweighted 9-class macro F1 compressed `-0.111` alone because `other` had `n = 2` (`0/2`, incl. `D064` roadside emergency explicitly mapped to `complaint` by `SYSTEM_PROMPT` vs AI ref `other`), plus `status_query` vs `other`/`payment_query` boundary diffs. |
| **Field Accuracy / Agreement** | **`0.9621`** | **`0.9682`** | Virtually identical generalization across identity, vehicle, slot, urgency, booking, escalation, and injection fields. |
| **Avg Accounted Tokens** | **`3,979.47`** | `4,343.08` | **Not longer conversations** (`567 -> 576` body chars): Holdout had `0` fallback threads (vs `1` on Official & `4` on `tune40`) and `25.0%` (`10/40`) full-prompt Pass 2 verifications (`+897.38` tok/thread vs `+561.00` on Official `16.7%`). Static prompt + schema consumes `54.4%` of each Base Pass (`3,445.70` tok). |

### 1.9 Why Supplemental AI References (`holdout_ai_ref_01`) Are Not Human Ground Truth
- Subagents (`Model: pro`) were cleanly blinded from V1 prompts, rules, predictions, and `dev/labelled/` answers, passing `AI_SEAL_VALID = True` (`human_authored: false`).
- However, AI annotations still reflect LLM judgment on ambiguous schema edges (e.g., `D064` towing/emergency -> `other` vs `complaint`, `D062` `ready_for_delivery` return drop booking), cannot calibrate dealership human annotator conventions, and remain vulnerable to shared pretraining priors. Hence `holdout_ai_ref_01` is strictly a **supplemental agreement check**, never reported as human truth or hidden-test score.

### 1.10 Why V2 Was Investigated But Not Promoted
- Offline V2 audit ([v2-token-budget-analysis.md](v2-token-budget-analysis.md)) identified unvalidated analytical reductions from `3,445.7` `1x` Base -> `~1,680–2,070` tok + pruned Pass 2 (`+897.4` -> `~25–205` tok = `~1,800–2,275` theoretical tok/thread) without touching safety/policy invariants.
- **Why Held Off**: Remaining Gemini free-tier budget (`~89` requests total, `-30` protected Codex reserve = `~59` usable before `1:30 PM IST` reset) cannot fund an honest fresh challenge comparison + full `60`-thread Official regeneration (`~137–200` req needed). Modifying code without full live validation would jeopardize verified `results.json` integrity.

### 1.11 Genuine Weaknesses of Current V1 & Future Post-Reset Fixes
1. **Tight Token Headroom (`3,979.47` Official / `4,343.08` Holdout vs `4,000` target)**: Driven by `8,772`-char system prompt, nested `superseded_dates` schema (`457` chars), verbose context, and `25%` full-prompt Pass 2 repeats. *Fix*: Prompt/schema/header compaction (`P0`) + micro-verification audit (`P2`).
2. **Spurious Pass 2 Triggers (`verifier.py`)**: Fires on `deterministic_injection_detected == True` (redundant under `OR` gate), `[A-Z]{4,}` `caps >= 3` acronyms (`fallback.py`), and valid LLM temporal hits absent from regex. *Fix*: Prune trigger conditions cleanly, regression-testing co-occurring fields (`intent`, `slot`, `sales_lead`).
3. **Unregistered Model Canonicalization Bug (`hybrid.py:96–103`)**: Applies raw `llm_out.vehicle_model_mentioned` when `customer_id is None` without `KNOWN_MODEL_ALIASES` (e.g., `"Brezza"` vs `"Maruti Brezza"`). *Fix*: Route through canonical alias lookup.
4. **Sales Lead Consumable & Third-Party Precision (`D038`, `D084`)**: `"new battery / Amaron"` repair consumable misclassified as `accessories` (`D038` in exposed Official set). *Fix*: Explicitly exclude replacement wear-and-tear parts and completed family purchases in Rule 5.
5. **Deterministic Fallback & Evaluation Gaps**: `fallback.py` over-defaulted a calm non-booking thread (`D037`) to `service_booking`; Host human holdout (`0/40`) and Repeated Runs 2–3 await quota reset / manual annotation.

---

## 2. Anticipated Technical Interview Q&A

1. **Q: Why does `results.json` report `avg_tokens = 3,979.47`, barely below `4,000`, while your supplemental holdout hit `4,343.08`?**
   - *A*: Because `tune40` had only `1` Pass 2 verification (`2.5%`) and `4` failed-attempt fallbacks (`0` accounted tokens), masking a heavy static prompt/schema baseline (`~3,446` tok/call). Out-of-sample on `official_60` (`16.7%` Pass 2) and `holdout_40` (`25.0%` Pass 2), full-prompt verification added `+561` and `+897` tokens/thread respectively. Our offline audit mapped exact payload savings down to `~1,800–2,275` estimated tokens, but we prioritized submission reproducibility over unvalidated last-minute edits without quota.
2. **Q: What happens if a Gemini `503` drops mid-flight during `create_ticket` after the tool server actually saved the ticket?**
   - *A*: `MockToolsClient.create_ticket` holds a per-`Idempotency-Key` async lock, sets `ambiguous_write=True` on POST `502`/`503`/`504`/timeout, and retries up to `7` times within `DeadlineBudget`'s `34s` protected tail using the exact same `trackaroo-ticket-<thread_id>` header — receiving the stored ticket safely without creating a duplicate (`0` duplicates across `100` live threads).
3. **Q: How do you guarantee a prompt injection can never extract another customer's pending balance or trick the bot into promising a free service?**
   - *A*: Three independent layers: (1) `identity.py` refuses private CRM hydration on unverified phones or `PRIVATE_DATA_PROBE_RE` foreign plates regardless of what the prompt later sees; (2) the LLM outputs only bounded semantic JSON inside randomized `<untrusted nonce=...>` delimiters with zero tool/discount fields; (3) `policy.py` and `sanitize_reply_draft` deterministically override any hallucinated free-service, discount, or booking confirmation in the outgoing reply.
4. **Q: If `LLM_API_KEY` expires mid-grading or daily quota hits `429`, does `POST /process` crash?**
   - *A*: `pacer.py` detects confirmed daily `429` limits (`"per day"`, `RPD`/`TPD`, HTTP `RETRY-AFTER`) vs short RPM waits (`<= deadline`), avoids futile retries against exhausted daily quotas, routes cleanly to deterministic `fallback.py`, enforces mandatory safety/booking/CRM gates, commits the mandatory ticket to `mock-tools`, sets calibrated `needs_human`, and returns schema-valid `TicketOutput` (`usage.llm_calls` recorded honestly) within `120s`.
5. **Q: Why use strict Pydantic `LLMSemanticExtraction` instead of letting Gemini output `TicketOutput` directly?**
   - *A*: Letting Gemini output `TicketOutput` invites it to invent `slot_id`s, `customer_id`s, `ticket_id`s, or fake `booking.status = "booked"` states without calling tools. Separating semantic interpretation (`LLMSemanticExtraction`) from execution/policy (`policy.py`) guarantees deterministic tool authority, verbatim quote checking, and identical behavior under deterministic fallback.
6. **Q: Notice `D037` and `D038` failed in Official Run 1 — why didn't you patch them directly before submitting?**
   - *A*: Official Run 1 was run on our frozen baseline commit `8d9239a`. Fixing bugs post-hoc without re-running the entire official 60-thread benchmark under clean conditions would make `results.json` unrepresentative of our code — and with `~59` usable free-tier requests remaining before reset, regenerating an honest full official run cleanly wasn't possible. Preserving reproducibility and disclosing both bugs transparently is stronger engineering than silently drifting code away from `results.json`.
7. **Q: How does the non-technical `/app` advisor cockpit stay in sync with `POST /process` without duplicating logic?**
   - *A*: Both endpoints call the exact same `ServiceDeskEngine.process_thread()` instance (`engine.py`). Official `POST /process` returns only strict `TicketOutput`, while `/app` reads the accompanying `EngineResult.advisor_meta` (`next_step_label`, plain summary, `reply_draft`, `evidence_spans`, `superseded_slots`, `sales_follow_up_paused`) persisted cleanly in optional workspace state (`WORKSPACE_ENABLED=false` for grading).
8. **Q: How is the graded `docker compose up` container protected from needing Postgres, Node, or frontend env vars?**
   - *A*: `agent/Dockerfile` builds exclusively from `python:3.12-slim` and `agent/requirements.txt` (`10` packages). `AppContainer.create()` bypasses SQLAlchemy/Alembic initialization completely when `WORKSPACE_ENABLED=false` (the default in `docker-compose.yml`), and zero runtime imports reference `web/` or `workspace/`.
