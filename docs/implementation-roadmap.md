# Implementation Roadmap (Phase 2 Execution Plan)

> Phase 1 (Discovery, Audit & Architecture Consolidation) concludes upon user review of these documents. **Full application implementation starts only after Phase 1 sign-off.**

## Milestone 1: Environment Bootstrap & Foundation (`agent/` Skeleton + Storage)
- **Actions**:
  - Start Docker Desktop daemon and verify `docker compose up mock-tools` boots cleanly.
  - Initialize `agent/` Python 3.12+ project structure, `Dockerfile`, `requirements.txt`, Pydantic v2 strict `thread`/`ticket` schemas, and `docker-compose.yml` (`agent` on `:8000`, `mock-tools` on `:8081`).
  - Implement portable SQLAlchemy storage layer (`SQLite` default locally, `PostgreSQL` via `DATABASE_URL`).
- **Exit Gate**: `docker compose up` starts both services healthy; `POST /process` validates requests/responses against official JSON schemas; `pytest` runs starter-kit + schema contract tests.

## Milestone 2: Deterministic Sandwich Core & Resilient `mock-tools` Client
- **Actions**:
  - Build `preprocess.py` (3-representation provenance, Devanagari-safe normalization, Jan 2027 `thread.now` calendar, plate/phone extraction, targeted PII masking).
  - Build `identity.py` (trust-layered sender-first lookup + controlled fallback + isolation guards).
  - Build `injection.py` (non-destructive hybrid signals + delimiter defense + invariant output guardrails).
  - Build `mock_tools.py` (`httpx.AsyncClient` with strict endpoint allowlist, deadline-aware backoff, `Idempotency-Key`, zero `/admin/*` calls).
  - Build `policy.py` & `evidence.py` (escalation floors, booking gate, sales tact gate, verbatim evidence verifier, deterministic fallback).
- **Exit Gate**: All deterministic unit, integration (`X-Test-Force-Fail`, `409`, `404`), and security (`15` ADR-003 scenarios) `pytest` suites pass offline with zero LLM dependency.

## Milestone 3: Provider Adapter, Rate-Limit Engine & Live Model Benchmarking *(Complete — Candidate Frozen at M3B Gate)*
- **Actions**:
  - Built `llm/adapter.py` (`gemini`, `groq`, `openrouter`, `ollama`) + `llm/pacer.py` (continuous leaky-bucket + sliding-window RPM/TPM pacer, `Retry-After` / Go-duration / `QuotaFailure` parsing, non-blocking `unknown_restriction` cooldown vs confirmed `daily_confirmed` cutoff, dynamic monotonic deadline manager, honest usage accounting).
  - Verified live free-tier quotas across Gemini (`3.5-flash-lite`, `3.5-flash`, `3.1-flash-lite-preview`, `3-flash-preview`, retired `2.5-flash*`, unstable `3.8-flash`/`gemma-4`) and Groq (`gpt-oss-120b`, `gpt-oss-20b`, `qwen3.8-27b`).
  - Benchmarked candidates on `dev_tune_40` and calibrated prompts (`v1`→`v4`), `pickup_drop` slot policy, and `thread.now` urgency handling; verified `docker compose` end-to-end on Python 3.12 (`mock-tools:8081` + `agent:8000` `POST /process`).
- **Exit Gate (Verified)**: Winning model `gemini / gemini-3.5-flash-lite` (`ENABLE_SECONDARY_VERIFICATION=true`, `LLM_STRONG_MODEL=""`) locked in `docs/model-selection.md` (`intent_f1=1.0000`, `field_accuracy=0.9773`, `booking_accuracy=0.975`, `esc=1.0/1.0`, `lead=1.0/1.0`, `inj=1.0`, `avg_calls=1.725`, `avg_tokens=3192.9`, `p50=14.6s`, `p95=37.2s`, `0` duplicates/missing/schema/forbidden violations); remaining quota budget preserved for Milestone 4.

## Milestone 4: Blind Holdout Annotation, Frozen Eval & Official `results.json`
- **Actions**:
  - Freeze candidate code, prompts, policies, and model config.
  - Perform blind human annotation of the 40 untouched `dev/unlabelled/threads/` (`eval/holdout_labels/`), verifying SHA-256 integrity of threads.
  - Execute frozen agent once against `blind_holdout_40` + execute 3-run default-chaos official eval (`FAILURE_RATE=0.15`, `MIN_DELAY_MS=1000`, `MAX_DELAY_MS=3000`) on `dev/labelled/`.
  - Commit pre-specified official `results.json` at repo root and record internal diagnostic/generalization report.
- **Exit Gate**: `results.json` valid and verified; generalization gap documented honestly; 0 duplicate tickets and 0 missing tickets.
- **Activation**: See the [evaluation plan](evaluation-plan.md) for the designated Run 1 workflow and the [human annotation guide](holdout-annotation.md) for independent review. Use the [provider quota observation](model-selection.md#8-milestone-4-quota-observation) to schedule repetitions.

## Milestone 5: Frontend Design Phase (`/` Landing Page & `/app` Advisor Cockpit)
- **Actions**:
  - Finalize product brand name (working name: *GaadiDesk*), typography, and automotive editorial design system.
  - Build Next.js App Router frontend (`web/`):
    - `/app` 3-column plain-language Tier-2/3 laptop cockpit (prioritized queue, unified WhatsApp/SMS thread with crossed-out superseded dates & bidirectional evidence highlights, editable draft composer with honest demo labeling, Next Step card, 1-click handover + notes + export, sales follow-up status + anger pause, collapsed Assistant Stats drawer, keyboard accessibility).
    - `/` commercial landing page for Indian dealership owners wired via Next.js `/api/*` Route Handlers (`maxDuration = 120`) to the real shared intelligence engine + isolated demo sandbox (rate-limited, session-scoped, cached fallback labeled clearly).
  - Run Playwright E2E accessibility, responsive, and interaction test suite.
- **Exit Gate**: All Playwright E2E checks pass cleanly; zero jargon on primary `/app` screen; zero fabricated claims on `/`.
- **Starting point**: [Milestone 5 preparation](milestone-5-preparation.md) maps the current repository to the proposed workspace routes and identifies the product review, session isolation and integration dependencies.

## Milestone 6: Live Deployment, Documentation Polish, `DECISIONS.md` & `ai-logs/`
- **Actions**:
  - Deploy `web/` on Vercel + containerized backend & isolated demo `mock-tools` on verified free container host (candidate: Render) + Neon free PostgreSQL; verify single live URL (`/` & `/app`), session isolation, and cold-start resilience.
  - Write concise `<= 1 page` `DECISIONS.md` backed strictly by measured data.
  - Export and sanitize chronological `ai-logs/` from Antigravity session records (confirming no secrets/PII).
  - Fresh-clone verification of `docker compose up` + `eval/run_dev.py` + `eval/score.py` + live URL smoke check.
- **Exit Gate**: Public GitHub repo, live URL, `results.json`, `DECISIONS.md`, and `ai-logs/` verified clean and submission-ready.
