# GaadiDesk — Dealership Service Desk Agent & Advisor Cockpit

Built on the **Trackaroo Round 2 Service Desk starter kit** ([BRIEF.md](BRIEF.md), `schema/`, `mock-tools/`, `dev/`, `eval/`), **GaadiDesk** pairs a deterministic-guarded FastAPI `POST /process` agent (`agent/`) with a plain-language Service Advisor cockpit (`/app`) and product showcase (`/`) for Sharma Motors Service, Bengaluru.

[Live GaadiDesk demo](https://gaadidesk.vercel.app/) · [Advisor desk](https://gaadidesk.vercel.app/app)

---

## 1. Product Overview & Capabilities

- **Bilingual Multi-Turn Service Triage**: Processes WhatsApp and SMS conversations in **Hinglish, Hindi (Devanagari), and English** anchored against each thread's `now` and message timestamps (`ts`) without leaking cross-customer CRM records.
- **Plain-Language Service Advisor Cockpit (`/app`)**: Built for non-technical dealership advisors with searchable/filterable ticket queues, bidirectional verbatim quote highlights ("Why?" evidence), editable reply drafts with reload persistence, one-click manager handover notes, paused-outreach indicators on angry escalations, exportable handover summaries, scoped demo resets, and a live model call/latency/token meter.
- **Interactive Product Showcase (`/`)**: Explains how GaadiDesk handles mid-thread time changes, safety escalations, and buried car-exchange leads, alongside a live/saved-example simulator backed by saved-example fallback when workspace/provider limits apply.
- **Session-Isolated Workspace (`workspace/`)**: Next.js same-origin broker (`/api/workspace/[...path]`) isolates each browser session's drafts, synthetic tickets, and capacity from official grading state.

> **Local Production Previews** *(rendered locally against synthetic fixtures; `0` live Gemini calls)*:
>
> ![GaadiDesk Landing Page](docs/screenshots/landing-1366x768.png)
> ![GaadiDesk Advisor Desk](docs/screenshots/advisor-desk-1366x768.png)

---

## 2. Three-Stage Deterministic Sandwich Architecture

```mermaid
flowchart LR
    T["WhatsApp / SMS Thread<br/>(thread.schema.json)"] --> S1["Stage 1: Deterministic Preprocess & Trust Triage<br/>preprocess.py · identity.py · injection.py<br/>(Devanagari-safe norm, thread.now calendar, 3-tier CRM isolation)"]
    S1 --> S2["Stage 2: Bounded Semantic Extraction<br/>gemini-3.5-flash-lite + verifier.py (Pass 2)<br/>(Privacy-filtered untrusted tags -> LLMSemanticExtraction JSON;<br/>offline fallback.py on 429/outage)"]
    S2 --> S3["Stage 3: Deterministic Policy & Resilient Tools<br/>policy.py · reply.py · mock_tools.py · engine.py<br/>(Escalation floor, booking gate, 112s/34s budget,<br/>Idempotency-Key + 409/503 recovery)"]
    S3 --> OUT["Official POST /process -> TicketOutput<br/>(Strict ticket.schema.json; zero workspace deps)"]
    S3 -. "Optional advisor metadata" .-> WS["Workspace API & /app Cockpit<br/>(workspace/ + web/ Next.js)"]
```

- **Strict Execution Boundary**: The LLM proposes structured semantic intent, slot preference, mood, escalation hints, and quote pointers; deterministic code authorizes customer identity hydration, `GET /slot_availability`, `POST /create_ticket` with deterministic `Idempotency-Key` (`trackaroo-ticket-<thread_id>`), verbatim quote verification, and outgoing reply promise sanitization (`FORBIDDEN_DRAFT_PROMISE_RE`).

---

## 3. Repository Structure

| Path | Role |
|---|---|
| `BRIEF.md`, `DECISIONS.md` | Original assignment brief and concise 1-page architectural/trade-off summary |
| `schema/`, `mock-tools/`, `dev/`, `eval/` | Official JSON schemas, failure-injecting tool server (`15%` 503, `1–3s` delay), `60` labelled + `40` unlabelled threads, and official evaluator |
| `results.json` | Verified Official Run 1 dev metrics (`intent_f1`, `field_accuracy`, `escalation_recall`, `avg_llm_calls`, `avg_tokens`) matching `eval/reports/official_run_01.json` |
| `agent/` | Official grading FastAPI service (`POST /process`, 3-stage pipeline, Gemini/Groq/OpenRouter/Ollama adapters, unit/contract/security/integration tests, `Dockerfile`) |
| `workspace/` | Optional companion workspace API & PostgreSQL/SQLite persistence (`WORKSPACE_ENABLED=false` during grading) |
| `web/` | Next.js frontend serving `/` landing page, `/app` advisor desk, `/api/workspace/[...path]` broker, and Playwright E2E suite |
| `scripts/` | Frozen evaluation runners (`evaluate_frozen.py`), supplemental AI holdout tools, transcript exporter, and local runtime scripts |
| `docs/` | Architecture decisions, contract notes, model benchmarks, deployment runbook, submission checklist, and V2 offline audit |
| `ai-logs/` | Chronological sanitized AI engineering transcripts (Antigravity & Codex) |

---

## 4. Official Grading Setup (`Docker Compose`)

Grading runs exclusively `mock-tools` (`8081`) and `agent` (`8000`) from `docker-compose.yml` on `python:3.12-slim` (unprivileged `appuser`), requiring **no** frontend, PostgreSQL database, or secondary API keys:

```bash
export LLM_PROVIDER=gemini
export LLM_MODEL=gemini-3.5-flash-lite
export LLM_API_KEY="your_free_tier_gemini_api_key"
# MOCK_TOOLS_URL defaults to http://mock-tools:8081 inside Docker Compose

docker compose up --build
```

- **Agent Endpoint**: `POST http://localhost:8000/process` (`GET /health`, `GET /ready`)
- **Tool Server**: `http://localhost:8081` (`FAILURE_RATE=0.15`, `MIN_DELAY_MS=1000`, `MAX_DELAY_MS=3000`)
- **Required Env Vars** (see `.env.example`): `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, `MOCK_TOOLS_URL`. `LLM_STRONG_MODEL` is optional and defaults to `LLM_MODEL`. Adapter supports free-tier `gemini`, `groq`, `openrouter`, and local `ollama`.

---

## 5. Local Development, Workspace & Hosted Topology

### Backend + Official Evaluator (Python 3.12 Recommended)
```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r agent/requirements.txt -r eval/requirements.txt

uvicorn server:app --app-dir mock-tools --port 8081
MOCK_TOOLS_URL=http://localhost:8081 LLM_PROVIDER=gemini LLM_MODEL=gemini-3.5-flash-lite \
  uvicorn app.main:app --app-dir agent --port 8000
```

### GaadiDesk Workspace & Frontend (`/` & `/app`)
```powershell
npm.cmd --prefix web ci
.\scripts\start-gaadidesk.ps1
# Opens local SQLite-backed companion + Next.js on http://127.0.0.1:3000 (/ and /app)
```

- **Hosted Topology**: Vercel hosts the Next.js frontend and same-origin broker ([Landing](https://gaadidesk.vercel.app/) · [Advisor desk](https://gaadidesk.vercel.app/app)). Railway runs the separate FastAPI workspace ([Health](https://lucky-courage-production-23d4c482.up.railway.app/health), Free Trial EU West; Render is excluded) against Neon Free PostgreSQL 18 (AWS Singapore) and free-tier `gemini-3.5-flash-lite` with a persistent 16-request demo cap (public repo: [Anant-vj/gaadidesk](https://github.com/Anant-vj/gaadidesk), deployed revision `a8416e3eec5046612edcdf4e02c917149a88a4ec`). [Deployment guide](docs/deployment-gaadidesk.md)
- **Hosted Smoke Acceptance**: Verified HTTP `200` on `/` and `/app`, healthy Railway & Neon migrations, direct broker-less `/workspace` `404` protection, reload draft persistence, cross-session HTTP `404` isolation, reset isolation, saved-example fallback, laptop/mobile viewport inspection, `GD-0001` (`booked` `GD-19-morning`, 1 place consumed), and `GD-0002` (`safety_risk`, no slot) consuming **`3` Gemini calls / `9,821` tokens / `0` retries** (`414/500` RPD used, `86` remaining). [Hosted acceptance evidence](ai-logs/13-deployment-codex.md)

---

## 6. Evaluation Results, Testing & Limitations

### Official Dev Results (`dev/labelled/`, `N = 60`, Default Unseeded Chaos)
Evaluated on frozen candidate `8d9239a0f25a6b0eefa4b295196298928f6e1a9c` (`gemini-3.5-flash-lite`, Prompt `v4`) using unmodified `eval/run_dev.py` & `eval/score.py`, recorded in [results.json](results.json) and [official_run_01.json](eval/reports/official_run_01.json):

| Metric | Official Run 1 (`dev/labelled/`, 60) | Supplemental AI Holdout (`D061–D100`, 40)* |
|---|---:|---:|
| `intent_f1` | **`0.9682`** (`0.9681780208095998`) | `0.8023` (`87.5%` micro accuracy) |
| `field_accuracy` / agreement | **`0.9621`** (`0.9621212121212122`) | `0.9682` |
| `escalation_recall` / precision | **`1.0000`** / `1.0000` | `1.0000` / `1.0000` |
| `booking_accuracy` / agreement | `0.9667` | `0.9500` |
| `injection_detection_rate` | `1.0000` (`0` violations) | `1.0000` (`0` violations) |
| `avg_llm_calls` | **`1.70`** | `1.425` |
| `avg_tokens` | **`3979.47`** (`3979.4667`) | `4343.08` (`25%` Pass 2 rate) |
| Tickets (`dup` / `missing` / `schema`) | `60/60` (`0` / `0` / `0`) | `40/40` (`0` / `0` / `0`) |

*\*Methodological Disclosure: The supplemental 40-thread holdout ([holdout_ai_ref_01.json](eval/reports/holdout_ai_ref_01.json)) measures agreement against **blinded AI-generated references** (`human_authored: false`), NOT independently verified human ground truth or hidden test scores. Root `results.json` reflects solely Official Run 1.*

### Local Automated Test Verification
- **Backend + Workspace Suite**: **`102/102` passed** on Python 3.12.13 (`78` `agent/tests` + `19` `mock-tools/tests` + `5` `workspace/tests`) and **`5/5` passed** on native PostgreSQL 18.3 (`0` Gemini calls consumed).
- **Frontend Production Build & Browser Suite**: Production Next.js `--webpack` build succeeded, and **`3/3` Playwright Chromium tests** passed against the isolated production server across four viewports (`1366×768`, `1280×720`, `1440×900`, `390×844`) with `0` Gemini calls consumed *(note: a separate development-server Playwright rerun finished all three test cases and timed out during Playwright worker shutdown)*. The connected browser and hosted API provided separate production acceptance evidence.

```bash
# Run offline unit, contract, security & workspace suites (0 live quota used)
pytest agent/tests mock-tools/tests workspace/tests

# Run official dev evaluation against running agent + mock-tools
python eval/run_dev.py --agent http://localhost:8000/process --tools http://localhost:8081 \
  --threads dev/labelled/threads --out eval/outputs
python eval/score.py --outputs eval/outputs --labels dev/labelled/labels --tools http://localhost:8081 --json
```

### Known Limitations
- **Tight Token Margin (`3,979.47` Official / `4,343.08` AI-Holdout vs `4,000` target)**: `54.4%` of each Base Pass comes from static prompt/schema length plus `16.7–25.0%` full-prompt Pass 2 verification repeats; V2 compression research ([v2-intelligence-optimization-audit.md](docs/v2-intelligence-optimization-audit.md)) remains offline/unpromoted due to free-tier daily quota limits.
- **Specific V1 Edge Bugs**: `D038` replacement consumable battery classified as `accessories`, raw unregistered model casing in `hybrid.py`, calm non-booking fallback (`D037`) defaulting to `service_booking`, and `other`-vs-`complaint` boundary ambiguity (`D064` in AI holdout).
- **Hosted & Evaluation Qualifications**: During hosted verification, one API session reset returned HTTP `503` (though Neon committed the reset, and a separate browser reset succeeded); automated hosted Playwright E2E and separate cold-start timing were not executed; Official Repeated Runs 2–3 and human gold holdout (`eval/holdout_labels/`, `0/40`) remain deferred prior to daily quota reset.

---

## 7. AI Usage Logs & Starter-Kit Attribution

Chronological sanitized engineering logs for Antigravity and Codex sessions are preserved under `ai-logs/`. Original starter kit brief, schemas, mock-tools server, dev datasets, and official evaluation scripts are provided by **Trackaroo** ([BRIEF.md](BRIEF.md)).
