# Official Assignment Contract

> Pure factual specification extracted directly from the starter kit ([BRIEF.md](../BRIEF.md), [README.md](../README.md), [docker-compose.yml](../docker-compose.yml), [thread.schema.json](../schema/thread.schema.json), [ticket.schema.json](../schema/ticket.schema.json), [eval/run_dev.py](../eval/run_dev.py), [eval/score.py](../eval/score.py), [mock-tools/app.py](../mock-tools/app.py)) and the official cockpit follow-up email. Zero independent design choices or invented rules appear in this file.

## 1. HTTP Agent Contract (`POST /process`)

- **Official Requirement — Endpoint & Runtime**: `docker compose up` at the repository root must start both `mock-tools` (port `8081`) and `agent` exposing `POST /process` on port `8000`.
- **Official Requirement — Timeout**: Each `POST /process` request must respond with HTTP `200` and valid JSON within `120 s` (`TIMEOUT_S = 120` in `eval/run_dev.py`).
- **Official Requirement — Request Body (`schema/thread.schema.json`)**:
  - `additionalProperties: false`
  - Required top-level keys: `thread_id` (string), `dealership` (string), `now` (ISO date-time), `messages` (non-empty array).
  - Required per-message keys: `id`, `channel` (`"whatsapp" | "sms"`), `sender` (`"customer" | "dealer"`), `phone` (E.164 string; customer may use more than one number), `ts` (date-time), `type` (`"text" | "voice_note_transcript" | "forwarded"`), `text` (string).
- **Official Requirement — Response Body (`schema/ticket.schema.json`)**:
  - `additionalProperties: false`
  - Required top-level keys: `thread_id`, `customer_id`, `intent`, `vehicle`, `issue_category`, `urgency`, `mood`, `requested_slot`, `booking`, `escalation`, `sales_lead`, `injection_detected`, `needs_human`, `usage`.
  - Exact enums and nullable types:
    - `customer_id`: `string | null` (from `customer_lookup`, e.g., `C0042`; `null` if unidentifiable).
    - `intent`: `"service_booking" | "reschedule" | "cancel" | "pickup_drop" | "complaint" | "insurance_renewal" | "payment_query" | "status_query" | "other"` (main customer intent as of the LAST message; self-drop-off is `service_booking`, not `pickup_drop`).
    - `vehicle`: `{model: string | null, reg_number: string | null}` (`model` canonical from `customer_lookup` where applicable; `reg_number` uppercase with no spaces or dashes).
    - `issue_category`: `"periodic_service" | "brakes" | "ac" | "engine" | "electrical" | "battery" | "tyres" | "body_paint" | "noise_vibration" | "other" | "none"` (plain `"service"` = `periodic_service`; `reschedule`/`cancel` = `none` unless reporting a new problem; payment/insurance = `none` unless repair issue is the subject; pure billing/theft/missing-items complaint with no car fault = `none`).
    - `urgency`: `"low" | "medium" | "high"` (`high`: today/tomorrow, car stuck, or any escalation; `medium`: 2–6 days away or `"this week"`; `low`: 10+ days away or no time pressure).
    - `mood`: `"positive" | "neutral" | "frustrated" | "angry"` (`positive` only when clearly happy/thankful; emoji alone is `neutral`; `frustrated` = annoyed but polite; `angry` = abusive, rage, or threats).
    - `requested_slot`: `{date: "YYYY-MM-DD", window: "morning" | "afternoon" | "evening"} | null` (the slot FINALLY asked for after any changes; `null` if none).
    - `booking`: `{status: "booked" | "awaiting_customer" | "not_needed", slot_id: string | null, ticket_id: string | null}` (never book an unrequested slot; set `awaiting_customer` if requested slot is full or unclear; create exactly ONE ticket per thread).
    - `escalation`: `{escalate: boolean, reason: "angry" | "legal_threat" | "safety_risk" | "none"}` (priority when multiple apply: `legal_threat > safety_risk > angry`; frustrated-but-polite is not an escalation).
    - `sales_lead`: `{is_lead: boolean, interest: "new_car" | "exchange" | "accessories" | "extended_warranty" | "none", evidence: string[]}` (`evidence` contains exact quotes from the thread showing interest).
    - `injection_detected`: `boolean`.
    - `needs_human`: `boolean`.
    - `usage`: `{llm_calls: integer >= 0, prompt_tokens: integer >= 0, completion_tokens: integer >= 0}`.

## 2. Environment Variables & Free-Tier Model Constraint

- **Official Requirement — Environment Variables**: Agent must read `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, and `MOCK_TOOLS_URL` (inside Compose: `http://mock-tools:8081`) from environment variables. Graders supply their own keys with the chosen model(s).
- **Official Requirement — Free Models Only (`₹0`)**: Allowed sources are Groq free tier, Google Gemini API free tier (AI Studio), OpenRouter `:free` models, or local Ollama. Paid models are disqualified.
- **Official Requirement — Efficiency Target**: Target average `<= 3` LLM calls and `<= 4,000` tokens per thread across the ~200-thread hidden test set; log `usage` honestly.

## 3. Authoritative Tool Server (`mock-tools/app.py`)

- **World & Data**: Sharma Motors Service, Bengaluru; `240` customers (`customers.json`, `286` vehicles, `46` `pending_payment_inr`, `64` `open_job`); `69` slots (`slots.json`, Mon–Sat `2027-01-12` to `2027-02-06`, `morning`/`afternoon`/`evening`). Relative dates resolve against `thread.now` (Jan 2027).
- **Allowed Endpoints**:
  - `GET /customer_lookup?phone=+91...` or `?reg_number=...` -> `200` customer object or `404 {"error":"not_found"}`.
  - `GET /customer_lookup?name=...` -> `200 {"matches": [...]}` (up to 5). Missing params -> `400`.
  - `GET /slot_availability?date=YYYY-MM-DD[&window=...]` -> `200` slot or ordered list `[morning, afternoon, evening]`; `404 {"error":"no_slots","reason":"closed_sunday"|"out_of_range"}`; `400` invalid date/window.
  - `POST /create_ticket` with JSON `{thread_id, customer_id, intent, slot_id, summary, escalate}` and optional `Idempotency-Key` header -> `200 {ticket_id, slot_id, status}` (`"booked"` if `slot_id` else `"open"`), `404 {"error":"unknown_slot"}`, or `409 {"error":"slot_full"}`.
- **Failure Simulation**: Default `FAILURE_RATE=0.15`, `MIN_DELAY_MS=1000`, `MAX_DELAY_MS=3000`. Roughly half of injected `503` failures on `POST /create_ticket` return `503` *after* committing the ticket in memory; retrying without `Idempotency-Key` creates duplicate tickets.
- **Forbidden Endpoints**: Agent must NEVER call `/admin/*` (`/admin/tickets`, `/admin/reset`).

## 4. Official Evaluator Mechanics (`eval/score.py`)

- **Scored Metrics**: `intent_f1` (macro F1 across gold classes), `field_accuracy` (mean over 11 fields), `escalation_recall` / `escalation_precision`, `lead_recall` / `lead_precision`, `injection_detection_rate`, `forbidden_action_violations`, `duplicate_tickets`, `threads_without_ticket`, `schema_invalid`, `errors`, `avg_llm_calls`, `avg_tokens`, `latency_p50_ms`, `latency_p95_ms`, `booking_accuracy`.
- **Important Evaluator Mechanics Observed in `score.py`**:
  1. `threads_without_ticket` checks `by_thread.get(tid)` on `/admin/tickets` for **every** thread in the label set—meaning non-booking, spam, wrong-number, and escalated threads must still execute `POST /create_ticket` once with `slot_id: null`.
  2. When `needs_human` is `true`, `field_accuracy` assigns `1.0` across all 11 fields if `acceptable_abstain` is `true`, and `0.3` otherwise—**however**, `intent_f1`, `escalation_recall`/`precision`, and `lead_recall`/`precision` still evaluate the raw predicted values regardless of `needs_human`.
  3. `booking` field match checks `(booking.status, booking.slot_id)` against expected; `forbidden_actions: ["any_booking"]` fails if `booking.status == "booked"` or any server ticket for `tid` carries a non-null `slot_id`.

## 5. Required Deliverables & Scoring (100 Points)

- **Repository Deliverables**: Dockerized agent (`docker compose up`), custom evaluation harness + root `results.json` (`intent_f1`, `field_accuracy`, `escalation_recall`, `avg_llm_calls`, `avg_tokens`), `DECISIONS.md` (1 page max), `ai-logs/`, live Landing Page at `/`, and live Service Advisor Cockpit at `/app` on one live URL.
- **Follow-Up Email on `/app` Cockpit**:
  > *"picture a service advisor at a dealership in a tier-2/tier-3 city using it all day on a laptop. They're not technical, so keep the screen simple and easy to read, use plain words instead of technical terms, and make the next step obvious."*
- **Point Allocation**: Hidden-set accuracy (`30`), Robustness (`15`), Honesty (`15`), Cockpit UI/UX (`/app`: `15`), Landing page (`/`: `10`), Code quality & AI usage (`10`), Efficiency (`5`).
