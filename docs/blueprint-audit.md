# Blueprint Audit & Fact Reconciliation

> Critical reconciliation of [Trackaroo Service Desk Agent Blueprint.docx](reference/Trackaroo%20Service%20Desk%20Agent%20Blueprint.docx) against the actual starter kit and current December 2026 provider/hosting verification.

## 1. Blueprint Findings Confirmed Valid

- **Core Sandwich Concept**: Separating deterministic pre-processing, identity lookup, retry-safe tool execution, and policy invariants from bounded LLM semantic reasoning directly matches starter-kit failure modes (`15%` `503`s, post-save `503` duplicates, `<= 3` calls / `<= 4,000` tokens target).
- **Idempotency Requirement**: Sending a deterministic `Idempotency-Key` tied to `thread_id` across `POST /create_ticket` retries prevents post-commit `503` duplicates (`mock-tools/app.py` lines 150–172).
- **Groq Llama Deprecation**: Verified via live web search—`llama-3.3-70b-versatile` and `llama-3.1-8b-instant` were removed from Groq self-serve/free access on August 16, 2026.
- **OpenRouter Unfunded `:free` Limit**: Verified at `50 RPD` (`< $10` lifetime credits) and `20 RPM`—unviable as the sole grading primary for 200 hidden threads.
- **Plain-Language Tier-2/3 Cockpit Direction**: Confirmed verbatim by the official follow-up email provided by the user.

## 2. Factual Mismatches & Internal Contradictions Caught in Blueprint

| Topic | Blueprint Claim / Assumption | Verified Reality | Resolution |
|---|---|---|---|
| `booking.status` enum | Claims `"confirmed"` in table | `ticket.schema.json` requires `"booked" \| "awaiting_customer" \| "not_needed"` | Enforce strict `ticket.schema.json` enums ([official-contract.md](official-contract.md)) |
| Ticket creation on non-booking/spam | Implies optional/skipped tickets in places | `eval/score.py` penalizes *every* thread lacking a record in `/admin/tickets` (`threads_without_ticket`) | Always execute `POST /create_ticket` once/thread (`slot_id: null` when non-booked) |
| Grading env-var contract | Proposes `LLM_STRONG_MODEL` + 20% split (`gpt-oss-20b` + `120b`) | `docker-compose.yml` passes only `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` | Single-model contract mandatory; optional `LLM_STRONG_MODEL` defaults to `LLM_MODEL` (ADR-002) |
| Groq free-tier headroom | Assumes `gpt-oss-20b` + `120b` comfortably give `2,000 RPD` / `400K TPD` | Live Dec 2026 search shows Groq tightening some free accounts to `10 RPM / 100 RPD` (`8K TPM / 200K TPD`) | Treat Groq `100 RPD` tightening as a critical risk; benchmark & verify live account quotas before choosing primary ([model-selection.md](model-selection.md)) |
| Gemini model quotas | Cites fixed `500 RPD` for `gemini-3.1-flash-lite` vs `20 RPD` for `2.5-flash` | Google removed static tables; exact limits are dynamic per AI Studio project (`gemini-3.1-flash-lite` also exists as preview tag) | Must verify directly against live AI Studio console/key ([model-selection.md](model-selection.md)) |
| Workshop bay scheduling | Proposes Bays `1–6`, PostgreSQL GiST `23P01`, `15-min SOFT_HOLD` | `mock-tools` models 3 windows/day (`morning`/`afternoon`/`evening`) in memory with integer `capacity` | **Rejected** fictional bays & GiST locks (ADR-001, ADR-009) |
| Cockpit complexity | Proposes `"LiveCSI™"`, `"PostgreSQL GiST"`, `"Ask Ops SanjAI SQL"`, `"10-Req Race Stress Widget"` | Official email demands zero technical jargon and plain everyday words for Tier-2/3 advisors | **Rejected** technical jargon & NL-to-SQL; moved technical metrics to collapsed drawer (ADR-006) |
| PII masking & injection deletion | Proposes masking numbers/plates and stripping injection text pre-LLM | Breaks `reg_number` extraction (`D045`) and verbatim `sales_lead.evidence` quotes (`ticket.schema.json`), and hides `injection_detected` context | Three-representation provenance + non-destructive untrusted flagging + verbatim reconstruction (ADR-003) |
| `needs_human` booking lock | Claims `needs_human: true` always sets `awaiting_customer` | `D039` (`acceptable_abstain: true`, `payment_query`) expects `booking.status: "not_needed"` | Decouple `needs_human` from unrelated `not_needed` intents (ADR-004) |
| Dev validation split | Suggests 40/20 split as untouched val | All 60 label summaries & 7 full threads were inspected during Phase 0 | Explicitly disclose exposure; preserve 40 `dev/unlabelled/` as true blind holdout (ADR-005) |
| Retry count math | Recommends fixed 6–7 retries (~25s worst case) | Fixed retry counts ignore elapsed LLM/`429` budget inside the `120 s` deadline | Replaced with single end-to-end deadline + deadline-aware retry admission (ADR-002, ADR-003) |

## 3. Hosting Details Not Covered by Blueprint

- **Render Free Tier**: Spins down after `15 min` idle (`30–50 s` cold start), `512 MB` RAM, and Render Free PostgreSQL expires after `30 days`.
- **Neon Free Tier**: `1 GB` per project without 30-day deletion (`100 CU-hr/mo`, sub-second scale-to-zero resume).
- **Vercel Hobby Tier**: Fluid Compute supports up to `300 s` `maxDuration`, eliminating Next.js proxy truncation risk for `< 120 s` backend calls when explicitly configured.
