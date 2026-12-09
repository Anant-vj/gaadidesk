# Project Status

> Single factual status ledger. Experiments or code tasks are marked complete **only** after execution and verification.

- **Current Phase**: Phase 2 — Milestone 1: Engineering Foundation, Strict Contracts and Workspace Persistence (**Complete — At Acceptance Gate**).
- **Application Implementation Status**: Milestone 1 implemented and verified (`agent/` foundation, strict schemas, dynamic deadline budget, SQLite/PostgreSQL persistence + Alembic, organized test skeleton, `docker-compose.yml` syntax validated). Core processing engine (`POST /process` returns honest HTTP `501`), LLM provider implementation, frontend, and deployment remain scheduled for Milestones 2–6.

## 1. Completed & Verified Work

1. **Workspace & Git Baseline**: Starter kit preserved untouched alongside `.gitignore` and `.env.example` on `main`.
2. **Consolidated Architecture & Governance (`docs/*`)**: `ADR-001` through `ADR-009`, dynamic deadline-reservation specification, Blueprint audit, dataset partition ([dataset-partition.json](dataset-partition.json)), and exposure log completed.
3. **Backend Foundation (`agent/app/`)**:
   - `config.py`, `exceptions.py`, `logging.py` (secret-redacting structured JSON logging).
   - `schemas/official.py` (strict Pydantic v2 `ThreadInput` and `TicketOutput` matching `schema/*.json` 1:1) & `schemas/internal.py` (separated `AdvisorMetadata`, `EvidenceSpan`, `TelemetryRecord`, `EngineResult`).
   - `deadline.py` (`DeadlineBudget` monotonic clock with dynamic per-operation reservations & mandatory `create_ticket` priority).
   - `tools/interface.py` & `llm/interface.py` (dependency injection interfaces).
   - `storage/` (SQLAlchemy 2.0 ORM + `WorkspaceRepository` + Alembic `0001_workspace_foundation.py` supporting SQLite and PostgreSQL, completely optional/decoupled from grading `POST /process`).
   - `main.py` & `deps.py` (`/health`, `/ready`, strict `422` validation + honest `501` on `POST /process`).
4. **Automated & Local Live Checks Verified in Isolated `.venv`**:
   - `agent/tests/` (`contract/`, `unit/`, `persistence/`): **41/41** passed (`1.11s`).
   - `mock-tools/tests/test_app.py`: **19/19** passed (`1.03s`).
   - Live local `uvicorn app.main:app` smoke test (`--app-dir agent --port 18000`, bypassing sandbox proxy env for loopback): `GET /health` returned `200`, `GET /ready` returned `200` (`workspace_db: "disabled"`), `POST /process` returned honest `501`.
5. **Holdout & Secret Hygiene Verified**:
   - All `40/40` `dev/unlabelled/threads/` SHA-256 hashes verified unchanged (`0` inspected).
   - Non-test secret scan returned `0` hits; sanitized Antigravity session log exported to `ai-logs/01-phase1-and-m1-foundation.md`.
6. **Container Config Validated**: `docker compose config --quiet` passed; `agent/Dockerfile` targets `python:3.12-slim` with non-root `appuser` and healthcheck.

## 2. Active Material Blockers

1. **Docker Hub TLS Certificate Blocker (Blocks Live Docker Image Build/Run)**: `docker compose up -d --build` failed pulling `docker.io/library/python:3.12-slim` with `tls: failed to verify certificate: x509: certificate signed by unknown authority` under the local proxy (`HTTP_PROXY`/`HTTPS_PROXY` on `127.0.0.1:54103`), and no `python:3.12*` base image is cached locally. Live container build/startup remains **Pending** until tested outside the intercepting proxy or with trusted registry CA certs.
2. **No LLM API Keys Configured Locally** (blocks Milestone 3 live quota checks and `dev_tune_40` benchmarking; does not block Milestone 2 offline deterministic sandwich).
3. **Hosted Platform Verification Pending**: Vercel, Render, and Neon accounts remain to be verified before Milestone 6 deployment.

## 3. Exact Next Step (Milestone 2 Upon Review Sign-Off)

1. Implement deterministic preprocessing (`preprocess.py`), trust-layered identity isolation (`identity.py`), hybrid injection shield (`injection.py`), resilient `mock-tools` HTTP client (`mock_tools.py`), policy/booking/tact gates (`policy.py`), verbatim evidence reconstructor (`evidence.py`), deterministic fallback engine, and `integration/` + `security/` test suites.
