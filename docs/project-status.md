# Project Status

> Single factual status ledger. Experiments or code tasks are marked complete **only** after execution and verification.

- **Current Phase**: Phase 2 — Milestone 2: Deterministic Processing Engine, Business Policy Enforcement, and Resilient Mock-Tools Integration (**Complete — At Acceptance Gate**).
- **Application Implementation Status**: Milestone 1 + Milestone 2 implemented and verified (`mock_tools.py`, `preprocess.py`, `identity.py`, `injection.py`, `evidence.py`, `fallback.py`, `policy.py`, `engine.py`, `POST /process` live end-to-end via deterministic fallback). LLM adapters/benchmarking (Milestone 3), blind holdout eval (Milestone 4), frontend (Milestone 5), and deployment (Milestone 6) remain scheduled.

## 1. Completed & Verified Work

1. **Milestone 1 Foundation (`a3edcfc`..`e98266f`)**: Git repo, `.gitignore`, `.env.example`, `docs/*`, strict `ThreadInput`/`TicketOutput` vs `EngineResult`, dynamic monotonic `DeadlineBudget`, optional SQLite/PostgreSQL SQLAlchemy + Alembic repository, and `docker-compose.yml`.
2. **Resilient Mock-Tools Client (`agent/app/tools/mock_tools.py`)**:
   - Allowlist strictly enforced (`/customer_lookup`, `/slot_availability`, `/create_ticket`; `/admin/*` blocked).
   - Reusable `httpx.AsyncClient` with `trust_env=False` (prevents proxy hijacking of internal service URLs), explicit connect/read timeouts clamped to `DeadlineBudget`, deadline-aware jittered backoff, deterministic `Idempotency-Key`, per-key `asyncio.Lock`, non-retryable `404`/`409` handling, and explicit outcomes (`confirmed`, `rejected_409`, `unresolved_503`).
3. **Deterministic Sandwich Pipeline (`agent/app/pipeline/`)**:
   - `preprocess.py`: 3 representations (`original`, `normalized`, privacy-filtered `llm_text`), chronological WA/SMS merge with deterministic tie-breaking, Devanagari-safe Unicode cleanup, Indian phone/plate normalization, `thread.now`-grounded calendar + temporal candidate extraction, delimiter escaping.
   - `identity.py`: Trust hierarchy separating metadata sender phones from untrusted text plates/names, preventing cross-customer private CRM disclosure, supporting unregistered customers (`customer_id: null`), and preserving multi-vehicle/name ambiguity (`needs_human`).
   - `injection.py`: Non-destructive multilingual injection detection (preserving embedded legitimate requests and avoiding false positives on lottery spam/discount queries) plus independent code-enforced draft/policy invariants.
   - `evidence.py`: Verbatim original customer quote reconstruction across Unicode/whitespace normalization with character offsets; rejects paraphrases and masked placeholders.
   - `fallback.py`, `policy.py`, & `engine.py`: Escalation priority (`legal_threat > safety_risk > angry` with negation/historical guards), conservative booking gate (never guesses slots; `409` recovery; mixed escalation + slot defers to `awaiting_customer`), calibrated `needs_human`, sales lead tact pause, and shared `ServiceDeskEngine` wired into `POST /process`.
4. **Automated & Live Chaos Verification**:
   - `agent/tests/`: **61/61** passed (contract, unit, persistence, security, and real `mock-tools` ASGI integration suites including `X-Test-Force-Fail: before|after`, `409`, `404`, and concurrent duplicate deliveries).
   - `mock-tools/tests/test_app.py`: **19/19** passed.
   - Live dual-server TCP evaluation (`eval/run_dev.py` + `eval/score.py`) on `dev_tune_40` under default chaos (`FAILURE_RATE=0.15`, `MIN_DELAY_MS=1000`, `MAX_DELAY_MS=3000`, `SEED=42`): `40/40` HTTP `200`, `0` errors, `0` schema invalid, `0` duplicate tickets, `0` missing tickets, `0` forbidden actions, surviving `17` real `503` failures (`intent_f1=0.757`, `field_accuracy=0.848`, `booking_accuracy=0.725`, `escalation_recall=1.000`, `escalation_precision=1.000`, `lead_precision=1.000`, `lead_recall=0.700`, `injection_detection_rate=1.000`, `latency_p50_ms=5395`, `latency_p95_ms=11566`, `avg_llm_calls=0.000`).
5. **Holdout & Secret Hygiene**:
   - `40/40` `dev/unlabelled/threads/` SHA-256 checksums verified unchanged (`0` inspected).
   - Non-test secret scan: `0` hits. Sanitized AI logs exported to `ai-logs/01-phase1-and-m1-foundation.md` and `ai-logs/02-milestone2-deterministic-engine.md`.

## 2. Active Material Blockers & Pending External Verifications

1. **Docker Hub TLS Certificate Blocker (Live Container Build Pending)**: Host shell sets ephemeral proxy `http://127.0.0.1:63049` with temp CA `SSL_CERT_FILE`, while Docker Desktop routes via `http.docker.internal:3128` without trusting that transient proxy CA inside its Linux VM (`x509: certificate signed by unknown authority` pulling `python:3.12-slim`). Python 3.12 container runtime verification remains **Pending**.
2. **PostgreSQL Live Runtime Verification Pending**: SQLAlchemy/Alembic schema & repository verified on SQLite (`PRAGMA foreign_keys=ON`); live PostgreSQL execution remains **Pending** until Neon/Postgres instance is connected.
3. **No LLM API Keys Configured Locally**: Blocks Milestone 3 live provider quota verification and `dev_tune_40` model benchmarking.

## 3. Exact Next Step (Milestone 3 Upon Review Sign-Off)

1. Implement `agent/app/llm/` (`adapter.py` supporting `gemini`, `groq`, `openrouter`, `ollama`; `pacer.py` for RPM/TPM & `Retry-After` / daily quota abort; `prompts.py` prefix-cache prompt; `verifier.py` experimental structural verification triggers), wire LLM pass + deterministic fallback cleanly inside `ServiceDeskEngine`, verify live free-tier quotas, benchmark candidates on `dev_tune_40`, and lock the single grading model in `docs/model-selection.md`.
