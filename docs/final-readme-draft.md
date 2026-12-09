# GaadiDesk — Dealership Service Desk Agent & Advisor Cockpit

Built on the **Trackaroo Round 2 Service Desk starter kit** (`BRIEF.md`, `schema/`, `mock-tools/`, `dev/`, `eval/`), **GaadiDesk** combines a schema-strict FastAPI `POST /process` agent (`agent/`) with a plain-language Service Advisor cockpit (`/app`) and product landing page (`/`) for Sharma Motors Service, Bengaluru.

---

## 1. Architecture Overview

GaadiDesk enforces a **Three-Stage Deterministic Sandwich** so free-tier LLMs handle multilingual semantic nuance (Hinglish, Hindi, English) while application code retains exclusive authority over tools, CRM privacy, and safety policies:

1. **Deterministic Preprocessing & Trust Triage** (`agent/app/pipeline/preprocess.py`, `injection.py`, `identity.py`):
   - Preserves immutable `original_messages`, normalizes Devanagari safely, extracts Indian plates/phones/date hints, anchors relative expressions strictly against `thread.now` and message timestamps, and resolves customers via 3 trust tiers (preventing cross-customer data leaks from untrusted text probes).
2. **Bounded Semantic Intelligence** (`agent/app/llm/`):
   - Supports `gemini`, `groq`, `openrouter`, and `ollama` behind a unified adapter (`adapter.py`) and quota-aware `ProviderRatePacer` (`pacer.py`).
   - Sends privacy-filtered turns inside randomized XML `<untrusted ... nonce=...>` tags, returning strict internal `LLMSemanticExtraction` (never `customer_id`, `slot_id`, or raw API instructions), with optional targeted Pass 2 verification (`verifier.py`) and deterministic offline fallback (`fallback.py`).
3. **Deterministic Policy & Resilient `mock-tools` Execution** (`policy.py`, `mock_tools.py`, `reply.py`, `engine.py`):
   - Enforces `legal_threat > safety_risk > angry` escalations, explicit booking authorization gates, `ALLOWED_TOOL_PATHS` allowlist (zero `/admin/*` access), a monotonic `112s` budget with a `34s` reserved tail for mandatory `POST /create_ticket`, and `Idempotency-Key` protection across post-save `HTTP 503` failures and `HTTP 409` slot conflicts.

---

## 2. Repository Structure

| Path | Purpose |
|---|---|
| `BRIEF.md`, `README.md` | Original Trackaroo Round 2 assignment brief & starter kit instructions |
| `schema/` | Official `thread.schema.json` and `ticket.schema.json` contracts |
| `mock-tools/` | Provided dealership tool server (`1–3s` delay, ~`15%` `HTTP 503` failure simulation) |
| `dev/` | `60` labelled practice threads (`dev/labelled/`) & `40` unlabelled threads (`dev/unlabelled/`) |
| `eval/` | Official runner (`run_dev.py`), scorer (`score.py`), and frozen evaluation reports (`eval/reports/`) |
| `results.json` | Verified Official Run 1 dev submission metrics matching `eval/reports/official_run_01.json` |
| `DECISIONS.md` | One-page summary of model choice, rate limits, rejected options, and known failures |
| `agent/` | Core submission agent (FastAPI, 3-stage pipeline, LLM adapters, tests, `Dockerfile`) |
| `workspace/` | Optional persistent workspace API & repository layer (SQLite/PostgreSQL; disabled during grading) |
| `web/` | GaadiDesk Next.js frontend (`/` landing page & `/app` Service Advisor cockpit) |
| `scripts/` | Evaluation helpers (`evaluate_frozen.py`, `ai_holdout_reference.py`), transcript exporter, and local launchers |
| `docs/` | ADRs, contract, model selection, evaluation reports, V2 offline audit, and checklists |
| `ai-logs/` | Chronological sanitized AI engineering transcripts |

---

## 3. Official Docker Compose Grading Setup

The grading container depends **only** on `agent/` and `mock-tools/` (`docker-compose.yml`, `python:3.12-slim` base, `appuser` non-root execution). No frontend, PostgreSQL database, or secondary API keys are required.

```bash
# Required official environment contract:
export LLM_PROVIDER=gemini
export LLM_MODEL=gemini-3.5-flash-lite
export LLM_API_KEY="your_free_tier_api_key"
# MOCK_TOOLS_URL defaults to http://mock-tools:8081 inside Compose

docker compose up --build
```

- **Agent Endpoint**: `POST http://localhost:8000/process` (`GET /health`, `GET /ready`)
- **Mock Tools**: `http://localhost:8081` (default chaos: `FAILURE_RATE=0.15`, `MIN_DELAY_MS=1000`, `MAX_DELAY_MS=3000`)

### Supported Free-Tier Providers
Configure `LLM_PROVIDER`, `LLM_MODEL`, and `LLM_API_KEY` via environment variables (see `.env.example`):
- **Google Gemini API (Recommended / Submission Default)**: `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite` (`500 RPD`, `15 RPM`, `250K input TPM`). `LLM_STRONG_MODEL` is optional and defaults to `LLM_MODEL`.
- **Groq / OpenRouter / Ollama**: Supported through the same unified provider adapter (`ollama` uses `OLLAMA_HOST`).

---

## 4. Local Development & Workspace / Frontend Modes

```bash
# 1. Backend virtual environment (Python 3.12 recommended)
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r agent/requirements.txt -r eval/requirements.txt

# 2. Run mock-tools + agent locally
uvicorn server:app --app-dir mock-tools --port 8081
MOCK_TOOLS_URL=http://localhost:8081 LLM_PROVIDER=gemini LLM_MODEL=gemini-3.5-flash-lite \
  uvicorn app.main:app --app-dir agent --port 8000
```

- **Workspace Persistence (`WORKSPACE_ENABLED=true`)**: Stores advisor queue state, handover notes, editable reply drafts, evidence spans, and telemetry separately from `TicketOutput` (supports SQLite or PostgreSQL via `DATABASE_URL`).
- **Demo Mode (`DEMO_MODE=true`)**: Scopes interactive demo `Idempotency-Key` headers per session and applies `DEMO_ALLOWED_ORIGINS`.
- **GaadiDesk Frontend (`web/`)**: Next.js application serving `/` (landing page) and `/app` (Service Advisor cockpit) proxying backend workspace APIs via `/api/workspace/[...path]` (see `scripts/start-gaadidesk.ps1`). *(Note: Live Vercel/Render/Neon deployment and full Docker PostgreSQL verification should only be marked complete after running deployment and `scripts/verify-gaadidesk-runtime.ps1` end-to-end.)*

---

## 5. Evaluation & Testing

### Official Evaluation Results (`dev/labelled/`, `N = 60`, Default Unseeded Chaos)
Measured on frozen candidate `8d9239a0f25a6b0eefa4b295196298928f6e1a9c` (`gemini-3.5-flash-lite`, Prompt `v4`) and recorded in root `results.json` and `eval/reports/official_run_01.json`:

| Metric | Value | Notes |
|---|---:|---|
| `intent_f1` | **`0.9682`** | (`0.9681780208095998`) across 9 classes |
| `field_accuracy` | **`0.9621`** | (`0.9621212121212122`) across 11 fields |
| `escalation_recall` | **`1.0000`** | (`1.0` recall & precision) |
| `avg_llm_calls` | **`1.70`** | Targets `<= 3.0` |
| `avg_tokens` | **`3979.47`** | Targets `<= 4,000` |
| Operational invariants | **`100%`** | `60/60` committed tickets, `0` duplicates, `0` schema errors, `0` forbidden bookings |

```bash
# Reproduce offline automated test suites (0 live LLM quota used)
pytest agent/tests mock-tools/tests

# Score official dev set against running agent & mock-tools
python eval/run_dev.py --agent http://localhost:8000/process --tools http://localhost:8081 \
  --threads dev/labelled/threads --out eval/outputs
python eval/score.py --outputs eval/outputs --labels dev/labelled/labels --tools http://localhost:8081 --json
```

### Supplemental Evaluation & Known Limitations
- **Blinded AI-Reference Holdout (`D061–D100`, `holdout_ai_ref_01.json`)**: `intent_f1 = 0.8023` (`87.5%` micro accuracy), `field_accuracy = 0.9682`, `escalation_recall = 1.0`, `avg_llm_calls = 1.425`, `avg_tokens = 4343.08` (`25%` Pass 2 repeat rate). Explicitly annotated as blinded AI agreement (`human_authored: false`), **not** human gold labels or hidden-test scores.
- **Known Limitations**: Tight `< 4,000` token headroom on Pass 2 triggers; raw unregistered model formatting in `hybrid.py`; `D038` replacement battery sales FP; `D037` calm fallback booking misclassification; repeated official runs 2–3 and human holdout (`0/40`) deferred by daily free-tier quota caps.

---

## 6. AI Usage Logs & Attribution
Sanitized engineering transcripts covering architecture interviews, deterministic/LLM build steps, live calibration, supplemental holdout, V2 audit, and submission preparation are stored chronologically in `ai-logs/`. Original starter kit schema, mock tool server, development threads, and evaluation scripts belong to Trackaroo (`BRIEF.md`, `README.md`).
