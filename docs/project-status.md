# Project Status

> Single factual status ledger. Experiments or code tasks are marked complete **only** after execution and verification.

- **Current Phase**: Phase 2 — Milestone 3B Complete (**Candidate Model Selected & Frozen at Milestone 3 Live Acceptance Gate**). Next: Milestone 4 (Blind Holdout Annotation & Official `results.json`).
- **Frozen Grading Configuration**: `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite`, `LLM_STRONG_MODEL=""` (intra-provider default), `ENABLE_SECONDARY_VERIFICATION=true`, `MOCK_TOOLS_URL=http://mock-tools:8081`.

## 1. Completed & Verified Work

1. **Milestone 1 Foundation (`a3edcfc`..`e98266f`)**: Git repo, `.gitignore`, `.env.example`, `docs/*`, strict `ThreadInput`/`TicketOutput` vs `EngineResult`, dynamic monotonic `DeadlineBudget`, optional SQLite/PostgreSQL SQLAlchemy + Alembic repository, and `docker-compose.yml`.
2. **Milestone 2 Deterministic Engine (`e6d4360`)**: Resilient `MockToolsClient`, three-stage `preprocess.py` / `identity.py` / `injection.py` / `evidence.py` / `fallback.py` / `policy.py` / `engine.py` pipeline wired to `POST /process`.
3. **Milestone 3A Bounded LLM Architecture (`028552f`)**: Unified async provider adapter (`gemini`, `groq`, `openrouter`, `ollama`), strict `$defs`-inlined JSON schema, `ProviderRatePacer`, trigger-based Pass 2 verifier, 5-tier hybrid merge, grounded reply composer, and `scripts/benchmark_tune.py`.
4. **Milestone 3B Live Verification, Calibration & Freeze (Current)**:
   - **Live Provider Verification**: Verified real free-tier behavior on Gemini AI Studio (`gemini-3.5-flash-lite` confirmed viable across `> 243` live calls with `0` daily quota errors despite upstream transient `503` bursts; `gemini-3.5-flash` hit `20 RPD` cap; `gemini-2.5-flash*` returned `404`; preview/3.8/gemma-4 variants unstable/slow) and Groq (`openai/gpt-oss-120b` & `20b` hit `8,000 TPM` + `200,000 TPD` daily ceiling at ~50 threads/day; `qwen/qwen3.8-27b` throttled on `1,000 OTPM` and `HTTP 400 json_validate_failed`).
   - **Pacer, Adapter & Policy Refinements**: Updated `pacer.py` (strict `daily_confirmed` classification, non-poisoning `unknown_restriction` cooldowns, continuous Groq leaky-bucket refill, over-reserved token reconciliation in `record_usage()`, non-advancing sleep loop guard), `adapter.py` (`gemini-3*` `thinkingLevel=low`, `qwen` Pass 1 `reasoning_effort=none`, `x-should-retry` exit, `max_retries=3`), `prompts.py` (`v4`), `hybrid.py` (`pickup_drop` repair slot rule), `policy.py` (clean `thread.now` slot urgency without raw substring overrides on LLM output), `config.py` / `.env.example` / `docker-compose.yml` (`gemini-3.5-flash-lite` default), and `scripts/benchmark_tune.py` (`.env` child mapping, live-LLM enforcement, `agent.log` inspection).
   - **Measured `dev_tune_40` Winner (`tune40_gemini_35_flash_lite_v4_verify.json`)**: `intent_f1 = 1.0000` (`40/40`), `field_accuracy = 0.9773`, `booking_accuracy = 0.975`, `escalation_recall = 1.000`, `escalation_precision = 1.000`, `lead_recall = 1.000`, `lead_precision = 1.000`, `injection_detection_rate = 1.000`, `avg_llm_calls = 1.725` (`1` Pass 2 call on `D039` + `503` retries), `avg_tokens = 3,192.9`, `latency_p50_ms = 14,617`, `latency_p95_ms = 37,154`, `0` duplicates, `0` missing tickets, `0` schema errors, `0` forbidden actions (up cleanly from deterministic baseline `intent_f1 = 0.7573`, `field_accuracy = 0.8482`, `booking_accuracy = 0.725`, `lead_recall = 0.700`).
5. **Post-Edit Regression, Docker & Holdout Verification**:
   - `agent/tests/`: **78/78** passed (`10.75 s`) across `contract/`, `integration/`, `persistence/`, `provider/`, `security/`, and `unit/` suites.
   - `mock-tools/tests/test_app.py`: **19/19** passed (`3.75 s`).
   - **Docker Compose Python 3.12 Runtime (`mock-tools:8081` + `agent:8000`)**: Built cleanly on `python:3.12-slim`, verified container-to-container discovery (`MOCK_TOOLS_URL=http://mock-tools:8081`), `/ready` reporting `gemini / gemini-3.5-flash-lite`, and live `POST /process` on `D001` (`HTTP 200`, `booking.slot_id=S0116A`, `ticket_id=T00001`).
   - **Holdout & Secret Hygiene**: `40/40` `dev/unlabelled/threads/` SHA-256 hashes match `docs/dataset-partition.json` (`0` mismatches, `0` inspected); secret scan confirms `0` real credentials in non-test repo files.
   - **Candidate Freeze SHA-256 Fingerprints (`[:16]`)**:
     - `agent/app/config.py`: `062555567381e795`
     - `agent/app/llm/prompts.py`: `392111f6399725cf`
     - `agent/app/llm/verifier.py`: `145bd05c5e869a46`
     - `agent/app/pipeline/policy.py`: `8f3d05ef03539e6b`
     - `agent/app/pipeline/hybrid.py`: `dc874091e0704444`
     - `agent/app/pipeline/engine.py`: `9c3c5f1aa3f6fe00`

## 2. Remaining Pending Work & Limitations

1. **Unverified Exact AI Studio RPD Cap (`gemini-3.5-flash-lite`)**: HTTP 200 responses omit quota numeric headers. Over `243` cumulative requests/day succeeded live with zero daily caps, making ~200 threads (`~250–350` calls with transient 503 retries) likely feasible on typical ~500 RPD Flash-Lite quotas, subject to Google's dynamic per-project AI Studio cap.
2. **Untested Cross-Tier Groq Ablation (`gpt-oss-20b` + `strong=120b`)**: Blocked by `openai/gpt-oss-120b` reaching Groq's `200K TPD` daily cap (which independently disqualifies Groq from ~200 hidden threads).
3. **PostgreSQL Live Runtime Verification**: Deferred until hosted container + Neon Postgres setup in Milestone 6 (repository remains SQLite-verified and Alembic-portable).
4. **Milestones 4–6**: Blind holdout human annotation & frozen `blind_holdout_40` eval + 3-run `results.json` (Milestone 4), plain-language `/` & `/app` frontend (Milestone 5), and live deployment + `DECISIONS.md` polish (Milestone 6).
