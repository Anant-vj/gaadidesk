# Organized Test Suites

- `unit/` — Pure unit tests for config, logging, deadline budget, preprocessing, policy, evidence (M1+ active).
- `contract/` — Strict 1:1 schema verification against `schema/thread.schema.json` and `schema/ticket.schema.json` (M1 active).
- `persistence/` — Portable SQLite/PostgreSQL SQLAlchemy + Alembic repository and session-isolation tests (M1 active).
- `integration/` — Live `mock-tools` contract, `503` pre/post-commit recovery, `409` handling, and end-to-end `POST /process` tests (Milestone 2).
- `provider/` — Provider adapter `429`, exhausted daily quota, timeout, and fallback tests (Milestone 3).
- `security/` — Adversarial prompt injection, identity spoofing, delimiter escape, and demo isolation tests (Milestone 2–6).
