# Project Status

> Single factual status ledger. Experiments or code tasks are marked complete **only** after execution and verification.

- **Current Phase**: Phase 2 — Milestone 3: Bounded LLM Intelligence, Provider Integration, Semantic Reasoning, Model Benchmarking and Calibration (**Offline Engine & Tests Complete — Live Quotas & Benchmarking Blocked on API Keys**).
- **Application Implementation Status**: Milestone 1 + Milestone 2 + Milestone 3 bounded LLM intelligence layer implemented (`agent/app/llm/*`, `hybrid.py`, `reply.py`, `engine.py`, `scripts/benchmark_tune.py`). Live provider quota verification, live `dev_tune_40` cross-model comparison, blind holdout eval (Milestone 4), frontend (Milestone 5), and deployment (Milestone 6) remain pending.

## 1. Completed & Verified Work

1. **Milestone 1 Foundation (`a3edcfc`..`e98266f`)**: Git repo, `.gitignore`, `.env.example`, `docs/*`, strict `ThreadInput`/`TicketOutput` vs `EngineResult`, dynamic monotonic `DeadlineBudget`, optional SQLite/PostgreSQL SQLAlchemy + Alembic repository, and `docker-compose.yml`.
2. **Milestone 2 Deterministic Engine (`e6d4360`)**: Resilient `MockToolsClient`, three-stage `preprocess.py` / `identity.py` / `injection.py` / `evidence.py` / `fallback.py` / `policy.py` / `engine.py` pipeline wired to `POST /process`.
3. **Milestone 3 Bounded LLM Package & Hybrid Integration (Working Tree)**:
   - `agent/app/llm/schema.py` & `prompts.py`: Inlined strict JSON schema (`$defs`/`$ref`-free, `additionalProperties: false`) for `LLMSemanticExtraction`, compact cache-friendly system prefix, pattern-only few-shots, and per-request nonce `<untrusted_customer_messages>` delimiters.
   - `agent/app/llm/adapter.py` & `pacer.py`: `UnifiedLLMAdapter` supporting `gemini`, `groq`, `openrouter`, and `ollama` via official env vars (`LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, optional intra-provider `LLM_STRONG_MODEL`, `OLLAMA_HOST`); `ProviderRatePacer` enforcing sliding-window RPM/TPM limits, `asyncio.Semaphore` concurrency, `Retry-After` / Go-duration header parsing, immediate `DailyQuotaExhaustedError` short-circuiting on daily caps or `>180 s` resets, and honest `LLMCallLedger` token/missing-usage accounting.
   - `agent/app/llm/verifier.py`, `pipeline/hybrid.py`, `pipeline/reply.py`, `deadline.py`, & `pipeline/engine.py`: Structural/semantic trigger verification (`assess_verification_triggers()`, zero confidence thresholding or fixed 20% quota), 5-tier precedence merge (`merge_hybrid_candidate()`), pre-execution claim stripping and authoritative outcome composition (`compose_grounded_reply()`), and `DEFAULT_BOOKING_CONFLICT_FALLBACK_RESERVE_S = 10.0`.
   - `scripts/benchmark_tune.py`: Reproducible isolated runner restricted strictly to `dev_tune_40` and `dev_labelled_sanity_20`.
4. **Automated & Regression Verification**:
   - `agent/tests/`: **73/73** passed (`contract/`, `unit/`, `persistence/`, `provider/`, `security/`, and real `mock-tools` ASGI `integration/` suites — 12 new Milestone 3 tests added alongside all Milestone 1–2 tests).
   - `mock-tools/tests/test_app.py`: **19/19** passed.
   - Post-Milestone-3 offline deterministic fallback check via `scripts/benchmark_tune.py` on `dev_tune_40` (`FAILURE_RATE=0.15`, `MIN_DELAY_MS=1000`, `MAX_DELAY_MS=3000`, `SEED=42`, saved to `eval/reports/m3_offline_fallback_tune40.json`): `40/40` HTTP `200`, `0` errors, `0` schema invalid, `0` duplicate tickets, `0` missing tickets, `0` forbidden actions (`intent_f1=0.7573`, `field_accuracy=0.8482`, `booking_accuracy=0.725`, `escalation_recall=1.000`, `escalation_precision=1.000`, `lead_precision=1.000`, `lead_recall=0.700`, `injection_detection_rate=1.000`, `avg_llm_calls=0.000`, `latency_p50_ms=5358`, `latency_p95_ms=11365`).
5. **Holdout & Secret Hygiene**:
   - `40/40` `dev/unlabelled/threads/` SHA-256 checksums verified unchanged (`0` inspected).
   - Non-test secret scan: `0` hits. Sanitized AI logs maintained under `ai-logs/`.

## 2. Active Material Blockers & Pending External Verifications

1. **Missing Free-Tier LLM API Keys (Blocks Milestone 3 Live Benchmarking)**: `LLM_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`, and `OPENROUTER_API_KEY` are unset locally (and `ollama` is not installed). Live free-tier account header inspection (RPM/TPM/RPD/TPD), live `dev_tune_40` multi-model comparison, experimental Pass 2 verification uplift validation, 200-thread projection with measured tokens, and final single-model selection remain **Pending**.
2. **Docker Hub TLS Certificate Blocker (Live Container Build Pending)**: Host shell sets ephemeral proxy with temp CA `SSL_CERT_FILE`, while Docker Desktop routes via `http.docker.internal:3128` without trusting that transient proxy CA inside its Linux VM. Python 3.12 container runtime verification remains **Pending**.
3. **PostgreSQL Live Runtime Verification Pending**: SQLAlchemy/Alembic schema & repository verified on SQLite; live PostgreSQL execution remains **Pending** until Neon/Postgres instance is connected.

## 3. Exact Next Step (Complete Live Milestone 3 Before Milestone 4 Holdout)

1. Provide a free-tier `LLM_API_KEY` (Gemini and/or Groq), run `scripts/benchmark_tune.py` smoke tests and full `dev_tune_40` comparisons, measure 1-pass vs. trigger-based Pass 2 uplift, lock the winning model + `DECISIONS.md` config, and only then freeze configuration for Milestone 4 blind holdout evaluation.
