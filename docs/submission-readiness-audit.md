# GaadiDesk (Trackaroo Service Desk Agent) — Independent Submission Readiness Audit

> **Audit Scope & Execution Boundaries**: Read-only verification against [BRIEF.md](../BRIEF.md), [README.md](../README.md), [official-contract.md](official-contract.md), and the active repository state (`HEAD = 62af3cf`, plus Codex's uncommitted `web/` & `workspace/` work preserved untouched). **Zero** live LLM API requests were made, **zero** quota was consumed, **zero** files in `agent/`, `web/`, `workspace/`, `results.json`, or sealed reference annotations were altered.

---

## 1. Executive Verdict

- **Verified Submission Candidate (Backend Agent)**: Frozen commit **`8d9239a0f25a6b0eefa4b295196298928f6e1a9c`** (`LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite`, `LLM_STRONG_MODEL` defaults to primary, `ENABLE_SECONDARY_VERIFICATION=true`). V2 research ([v2-intelligence-optimization-audit.md](v2-intelligence-optimization-audit.md)) is explicitly **held out** from code due to quota constraints before submission.
- **Overall Status**: **Grading Core Ready Locally — Submission Delivery Blocked on Root `DECISIONS.md`, GitHub Push, Live Hosting, and Google Form.**
  - All core backend grading requirements (`POST /process`, strict schema compliance, mock-tools idempotency, safety/escalation gates, Docker Compose container isolation, honest `results.json`, and automated offline/eval tests) are **verified complete**.
  - Human holdout (`eval/holdout_labels/`, `0/40`) and Official Repeated Runs 2–3 remain **pending / quota-blocked** prior to the `1:30 PM IST Dec 10` free-tier reset, supplemented honestly by blinded AI holdout (`holdout_ai_ref_01`).

---

## 2. Requirement-to-Evidence Traceability Matrix

| # | Requirement (Source) | Status | Verified Evidence & Exact References | Notes / Gaps |
|---|---|---|---|---|
| **1** | **Official `POST /process` contract** (`BRIEF.md`, `README.md`, `<= 120s`) | **Verified complete** | [agent/app/main.py](../agent/app/main.py) (`@application.post("/process", response_model=TicketOutput)`), `process_deadline_s=112.0`, [official_run_01.json](../eval/reports/official_run_01.json) (`60/60` threads completed; median `11.514s`, P95 `34.401s`) | Strictly decoupled from advisor workspace |
| **2** | **Strict schema compliance** (`thread.schema.json`, `ticket.schema.json`) | **Verified complete** | [agent/app/schemas/official.py](../agent/app/schemas/official.py) (`extra="forbid"`, `StrictIsoDatetime`, `StrictBool`, `StrictNonNegInt`); `0` schema violations across Official 60 & Holdout 40 | Zero internal/advisor fields in `TicketOutput` |
| **3** | **Required environment variables only** (`LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, `MOCK_TOOLS_URL`) | **Verified complete** | [agent/app/config.py](../agent/app/config.py) (`Settings` aliases + Gemini default); no secondary keys or cloud DB required | Supports `gemini`, `groq`, `openrouter`, `ollama` |
| **4** | **Docker Compose grading compatibility** (`agent:8000`, `mock-tools:8081`) | **Verified complete** | [docker-compose.yml](../docker-compose.yml), [agent/Dockerfile](../agent/Dockerfile) (`python:3.12-slim`, `appuser`), [agent/requirements.txt](../agent/requirements.txt) | Note host proxy TLS nuance on Docker Hub builds previously documented in Milestone 1/2 |
| **5** | **Free-tier model configuration** (`README.md`, `BRIEF.md`) | **Verified complete** | `gemini-3.5-flash-lite` verified free-tier (`500 RPD`, `15 RPM`, `250K TPM`); `0` paid API calls made; offline [fallback.py](../agent/app/pipeline/fallback.py) tested | `LLM_STRONG_MODEL` unset by default (uses primary) |
| **6** | **Mock-tools integration & `/admin/*` exclusion** | **Verified complete** | [agent/app/tools/mock_tools.py](../agent/app/tools/mock_tools.py) (`ALLOWED_TOOL_PATHS` = `/customer_lookup`, `/slot_availability`, `/create_ticket`; `trust_env=False`; `5`/`7` retry bounds) | Never touches `/admin/*` at runtime |
| **7** | **Mandatory single ticket creation** (`1` ticket/thread, `0` missing) | **Verified complete** | [engine.py](../agent/app/pipeline/engine.py) (`34.0s` `DEFAULT_CREATE_TICKET_RESERVE_S` in [deadline.py](../agent/app/deadline.py)); `60/60` Official + `40/40` Holdout committed in `ticket_state.json` | Even terminal fallback (`Official` `1` thread) committed its ticket |
| **8** | **Booking authority & non-fabrication** (explicit ask + available slot + no escalation/ambiguity) | **Verified complete** | [policy.py](../agent/app/pipeline/policy.py) lines `163–176`, [engine.py](../agent/app/pipeline/engine.py) lines `263–363` (`409` falls back to `slot_id=None`, `awaiting_customer`); `0` forbidden bookings | AI-Holdout `booking_accuracy = 0.9500`; Official `0.9667` |
| **9** | **Idempotency & duplicate prevention** (`Idempotency-Key` + post-save `503` recovery) | **Verified complete** | `make_ticket_idempotency_key` (`trackaroo-ticket-<tid>`), per-key `asyncio.Lock`, `ambiguous_write` reuse across retries; `0` duplicate tickets across all `100` live runs | Tested against mock-tools chaos (`FAILURE_RATE=0.15`) |
| **10** | **Escalation priority & recall** (`legal_threat > safety_risk > angry` -> `urgency="high"`) | **Verified complete** | [policy.py](../agent/app/pipeline/policy.py) escalation floor + [hybrid.py](../agent/app/pipeline/hybrid.py); `escalation_recall = 1.000` & `escalation_precision = 1.000` (Tune 40, Official 60, Holdout 40) | Anger pauses sales pitches without deleting structured leads |
| **11** | **Sales opportunity detection & paused outreach** | **Verified complete** | `new_car`, `exchange`, `accessories`, `extended_warranty`, `none`; `sales_lead` precision `0.9091` (Official) / `0.8571` (Holdout), recall `0.9091` / `1.0000` | All `11` Official & `14` Holdout positives verified verbatim |
| **12** | **Prompt injection detection & defense-in-depth prevention** | **Verified complete** | [injection.py](../agent/app/pipeline/injection.py) (`HIGH_PRECISION_OVERRIDE_PATTERNS`, spoof detection, `FORBIDDEN_DRAFT_PROMISE_RE`), XML nonce delimiters, `1.000` detection rate | Mixed legitimate service asks preserved |
| **13** | **Evidence integrity & customer CRM privacy boundary** | **Verified complete** | [identity.py](../agent/app/pipeline/identity.py) Tiers 1–3 (blocks unverified foreign-plate probes; requires name corroboration on unknown phone), verbatim span extractor (`evidence.py`) | Zero unauthorized cross-customer disclosures |
| **14** | **Failure recovery & honest `UsageInfo` accounting** | **Verified complete** | [pacer.py](../agent/app/llm/pacer.py) (`429` temp vs confirmed daily classification) + deterministic fallback; exact provider token reporting on `200`, `0` accounted on `Official` `1` fallback | `0` accounted on failed `503`s noted honestly as unknown server usage |
| **15** | **Evaluation honesty & dataset isolation** | **Verified complete** | [official_run_01.json](../eval/reports/official_run_01.json) (`60` labelled dev under default chaos), [holdout_ai_ref_01.json](../eval/reports/holdout_ai_ref_01.json) (`human_authored: false`, blinded AI ref); `AI_SEAL_VALID = True` | Human holdout (`0/40`) and Repeated Runs 2–3 explicitly reported as incomplete |
| **16** | **Required `results.json`** (`5` scorer keys matching Official dev) | **Verified complete** | Root [results.json](../results.json) SHA-256 `0fb6ffe46a62dc1026211bd42bf5100ca3be989724668b764805a48a7c717532`: `intent_f1=0.9682`, `field_accuracy=0.9621`, `escalation_recall=1.0`, `avg_llm_calls=1.7`, `avg_tokens=3979.47` | Both `BRIEF.md:67` and `README.md:63` expect `results.json` at **repo root** (matches root `results.json` & all 5 fields in `official_run_01.json`) |
| **17** | **AI usage logs (`ai-logs/`)** | **Verified complete** *(hygiene note)* | `ai-logs/01` through `09` saved; [07-milestone5bc-codex.md](../ai-logs/07-milestone5bc-codex.md) present; `ai-logs/10` exported at audit close | Contains non-secret local paths (`C:\Users\anant`) — optional cleanup before public repo push |
| **18** | **Concise architecture decision summary (`<= 1 page` `DECISIONS.md`)** | **Pending (CRITICAL BLOCKER)** | Checked repo root: **`DECISIONS.md` does NOT exist yet** | Mandatory artifact named in both `BRIEF.md` and `README.md` |
| **19** | **Public GitHub repository hygiene & push** | **Pending (CRITICAL BLOCKER)** | Tracked files clean (`0` real secrets), `.gitignore` hides `.env`/holdouts/`eval/outputs` | Codex `web/` & `workspace/` changes + `results.json` currently uncommitted (`STATUS_LINES=34`); not yet pushed publicly |
| **20** | **Landing page `/` (GaadiDesk)** | **In progress under Codex** | Next.js `web/` implemented; Codex reported webpack build + `3` Playwright E2E + `8` viewport screenshots passing locally (`0` live Gemini calls) | Uncommitted locally; awaiting public live hosting URL |
| **21** | **Non-technical Service Advisor Cockpit `/app`** | **In progress under Codex** | `web/` `/app` + `/api/workspace/[...path]` + [workspace/api.py](../workspace/api.py) implemented; Codex reported `5` SQLite tests + Playwright E2E passing locally | Full PostgreSQL container verification (`scripts/verify-gaadidesk-runtime.ps1`) is **Implemented but not independently verified** |
| **22** | **Hosted deployment (`/`, `/app`, backend)** | **Pending (CRITICAL BLOCKER)** | [docs/deployment-gaadidesk.md](deployment-gaadidesk.md) written (Vercel + Render + Neon plan) | Not yet deployed to live public URLs |
| **23** | **Final Google Form submission** | **Pending (CRITICAL BLOCKER)** | Depends on `#18 DECISIONS.md`, `#19 Public GitHub URL`, `#22 Live URL (/, /app)`, & `LLM_PROVIDER`/`LLM_MODEL` declaration | Blocked until `#18`, `#19`, `#22` finish |
| **Opt-1** | **Human-annotated `eval/holdout_labels/` (`40` threads)** | **Pending** | [scripts/annotate_holdout.py](../scripts/annotate_holdout.py) intact (`0/40` labelled) | Replaced during Milestone 4 by blinded AI holdout (`holdout_ai_ref_01`) |
| **Opt-2** | **Official Repeated Runs 2 & 3 (`official --run 2/3`)** | **Blocked** | Runner supports `--run 2/3`; cannot execute (`~136–204` req needed vs `~89` est. remaining minus `30` Codex reserve = `~59` usable before `1:30 PM IST` reset) | Disclose cleanly in `DECISIONS.md` |
| **Opt-3** | **V2 Token/Intent Candidate** | **Optional enhancement** | Read-only research preserved in [v2-intelligence-optimization-audit.md](v2-intelligence-optimization-audit.md) (`~1,800–2,275` unvalidated est. tok/thread) | Intentionally deferred (`59` usable req insufficient for honest benchmark + 60-thread rerun) |

---

## 3. Grading Environment Independence Audit

Inspected [docker-compose.yml](../docker-compose.yml), [agent/Dockerfile](../agent/Dockerfile), [agent/requirements.txt](../agent/requirements.txt), [agent/app/deps.py](../agent/app/deps.py), and [agent/app/config.py](../agent/app/config.py):

- **Zero External Infrastructure Assumptions**:
  - `docker-compose.yml` starts only two containers: `mock-tools` (`8081`) and `agent` (`8000`).
  - Inside `agent`: `WORKSPACE_ENABLED=${WORKSPACE_ENABLED:-false}`, `DATABASE_URL=${DATABASE_URL:-}`, `DEMO_MODE=${DEMO_MODE:-false}`, `LLM_STRONG_MODEL=${LLM_STRONG_MODEL:-}`. When unset, `AppContainer.create()` skips workspace DB/Alembic initialization completely (`deps.py`).
  - `agent/requirements.txt` pins `10` core backend packages (`python:3.12-slim` image, non-root `appuser`, `PYTHONPATH=/app`) with zero runtime imports of `web/`, `workspace/`, `eval/`, `dev/`, or hardcoded host paths (`C:\` hits in runtime code = `0`).
- **Subtle Config Observation (Safe Default)**: `docker-compose.yml` does not explicitly pass `ENABLE_SECONDARY_VERIFICATION`, so the graded container relies safely on `Settings.enable_secondary_verification` defaulting to `True` (`agent/app/config.py:49-51`).
- **Offline Grader Behavior**: If a grader provides an invalid/missing key, `config.py` does not crash startup; requests cleanly route through deterministic extraction + `mock-tools` ticket creation with `needs_human` safeguards.

---

## 4. Submission Artifact & Provenance Audit

- **`results.json` Integrity**: Root `results.json` (`0fb6ffe46a62dc1026211bd42bf5100ca3be989724668b764805a48a7c717532`) matches `eval/reports/official_run_01.json` across all `5` official scorer metrics (`intent_f1: 0.9681780208095998`, `field_accuracy: 0.9621212121212122`, `escalation_recall: 1.0`, `avg_llm_calls: 1.7`, `avg_tokens: 3979.4666666666667`), generated from frozen candidate `8d9239a0f25a6b0eefa4b295196298928f6e1a9c` against unmodified `eval/score.py`.
- **Repo Root `results.json` Verification**: Verified directly in both [BRIEF.md](../BRIEF.md) line 67 (*"plus a `results.json` file in the repo root"*) and [README.md](../README.md) line 63 (*"`results.json`"*): root `results.json` is the sole official file path required (`eval/results.json` is unnecessary).
- **Blind AI Holdout Honesty**: [holdout_ai_ref_01.json](../eval/reports/holdout_ai_ref_01.json) cleanly reports `intent_f1 = 0.8023`, `field_accuracy = 0.9682`, `avg_tokens = 4343.075`, `human_authored = false`, `AI_SEAL_VALID = True` (`65d6be14...`), never mislabeled as human truth or hidden-test score.

---

## 5. Public Repository Security & Hygiene Audit

Inspected `275` tracked files + working tree (`STATUS_LINES=34`, excluding `.venv`, `node_modules`, `.next`, `__pycache__`):

- **Credentials & Database Secrets**: **`0` leaked API keys or real credentials.** Pattern matches (`google_key`, `groq_key`, `db_pw`) hit only:
  - Test fixtures (`agent/tests/unit/test_config_and_logging.py`)
  - Safe placeholder template (`.env.example`)
  - Dynamic runtime-generated throwaway container password in `scripts/verify-gaadidesk-runtime.ps1`.
- **Ignore Rules (`git check-ignore`) Verified Clean (`True`)**: `.env`, `eval/holdout_labels/*`, `eval/ai_reference_labels/*`, `eval/outputs/*`, `web/node_modules/*`, `workspace/.preview/*`, `web/.next-verify/*` (`web/.gitignore`).
- **Uncommitted Files Audit (`STATUS_LINES=34`)**: Contains Codex's M5B/M5C work (`web/`, `workspace/`, `docs/`, `scripts/`) plus untracked `results.json` and recent audit docs. Must be reviewed/committed before pushing publicly (keeping ignored outputs/secrets untracked).
- **Non-Secret Hygiene Finding**: Absolute local workspace paths (`C:\Users\anant\...`) appear inside markdown links/transcript exports in `ai-logs/01`–`04`, `08`, `09` (and `.next-verify/` which is gitignored). They contain zero secrets, but optionally scrubbing Windows username paths to repo-relative links is recommended before making the repo public.

---

## 6. Critical Submission Blockers vs Optional Improvements

### Critical Submission Blockers (Must Complete Before Deadline)
1. **Author concise root `DECISIONS.md` (`<= 1 page`)**: Document model choice (`gemini-3.5-flash-lite`), `503`/idempotency/`429` handling, rejected Groq/`3.5-flash`/free alternatives + V2 research pause, and honest known weaknesses (`4,343` AI-holdout tokens, `other` edge boundary, single fallback on `D037`, `D038` battery lead FP).
2. **Verify `README.md` integration**: Merge concise user-facing product & setup details from [final-readme-draft.md](final-readme-draft.md) cleanly once Codex completes M5B/M5C.
3. **Verify & Commit Codex M5B/M5C Workspace (`web/`, `workspace/`, `results.json`, `docs/`)**: Run non-AI offline/Postgres checks (`scripts/verify-gaadidesk-runtime.ps1`), stage scoped files cleanly (preserving frozen V1 `agent/` invariants), and push to the public GitHub repository.
4. **Deploy Live Hosted URL (`/`, `/app`, Backend API)** per [deployment-gaadidesk.md](deployment-gaadidesk.md) and protect public demo quotas against abuse.
5. **Submit the Official Google Form** with public GitHub repo URL, live URL, and exact `LLM_PROVIDER=gemini` / `LLM_MODEL=gemini-3.5-flash-lite` configuration.

### Optional Improvements (Non-Blocking / Post-Reset Only)
- Mirror/clean local `C:\Users\anant` username paths in `ai-logs/`.
- Run `eval/evaluate_frozen.py` Official Repeated Runs 2 & 3 (`--run 2`, `--run 3`) after daily quota resets (`1:30 PM IST Dec 10`).
- Execute human gold labeling on `eval/holdout_labels/` (`D061–D100`).
- Implement and gate V2 prompt/context/verifier optimization (`exp/v2-efficiency`) only after full quota reset and fresh sealed synthetic benchmarking.
