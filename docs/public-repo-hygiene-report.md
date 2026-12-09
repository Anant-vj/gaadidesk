# GaadiDesk (Trackaroo Service Desk Agent) — Public Repository Hygiene Report

> **Scope & Boundaries**: Non-destructive security, attribution, and artifact hygiene inspection across all commits in `git rev-list --all`, `275` tracked files, untracked candidate files (`web/`, `workspace/`, `docs/`, `scripts/`, `eval/reports/`, `ai-logs/`), `.gitignore` rules, and `.env.example`. Zero Git history rewrites, zero deletions, and zero secret values printed.

---

## 1. Secrets & Credential Scan Results

| Scope Inspected | Method | Findings | Classification |
|---|---|---|---|
| **Full Git History (`git rev-list --all`)** | `git grep -nE` for Gemini (`AIza...`), Groq (`gsk_...`), OpenRouter (`sk-or-v1-...`), GitHub PATs, and `postgresql://` creds | Matched **only 1 file** across all commits: `agent/tests/unit/test_config_and_logging.py` (`4` synthetic test dummy values: `AIzaSyD...`, `gsk_secretToken...`, test DB URIs) + `.env.example` placeholder comments | **Clean — `0` real secrets in Git history** |
| **Tracked Application & Tool Code (`agent/app/`, `mock-tools/`, `eval/`)** | Regex scan (`34` `agent/app` files, `6` `mock-tools` files) | `0` API keys, bearer headers, or DB passwords | **Clean** |
| **Codex Uncommitted Sources (`web/`, `workspace/`, `scripts/`, `eval/reports/`, `tests_e2e/`)** | Directory walk skipping `node_modules/`, `.next/`, `.next-verify/`, `__pycache__/`, `.preview/`, binaries | **`0` real secrets** (`scripts/verify-gaadidesk-runtime.ps1` had `1` regex match for a dynamic per-container throwaway UUID Postgres password generated locally during verification tests) | **Clean** |
| **AI Session Logs (`ai-logs/01` – `ai-logs/10`)** | Regex scan + [export_ai_logs.py](../scripts/export_ai_logs.py) (`Bearer`, `AIza`, `gsk_`, `sk-or-v1-`, DB URI scrubbing) | **`0` real API keys, tokens, bearer headers, or DB passwords** | **Clean for credentials** |

---

## 2. Ignore Rules & Sensitive Runtime / Holdout Data Protection

Verified via `git check-ignore`:
- **Secrets**: `.env` and `.env.*` (with `!.env.example`) -> **Ignored (`True`)**.
- **Private Holdout & Raw Outputs**: `eval/holdout_labels/`, `eval/ai_reference_labels/`, `eval/outputs/` -> **Ignored (`True`)**.
- **Raw Unsanitized Transcripts & Scratch Artifacts**: `.raw_transcripts/`, `*.jsonl`, `ai-logs/*.raw.*`, `ai-logs/raw/` -> **Ignored (`True`)**.
- **Build & Runtime Caches**: `web/node_modules/`, `web/.next/` (`web/.gitignore`), `web/.next-verify/` (`web/.gitignore`), `workspace/.preview/`, `.venv/`, `*.db*`, `*.sqlite*` -> **Ignored (`True`)**.
- **Official Submission Root Artifact**: `results.json` explicitly preserved per `.gitignore:38`.

---

## 3. Non-Secret Personal Path Hygiene Finding

- **What Was Found**:
  - `web/`, `workspace/`, `scripts/`, `eval/reports/`, and `agent/app/` contain **`0`** Windows user directory paths (`C:\Users\<user>`).
  - Our exported Antigravity markdown logs (`ai-logs/01`, `02`, `03`, `04`, `08`, `09`, `10`) contain non-secret local `file:///C:/Users/anant/Desktop/Build%20Proto/Trackaroo%20Assignment/...` markdown links and transcript log paths (`01`: `26`, `02`: `2`, `03`: `5`, `04`: `6`, `08`: `11`, `09`: `16`, `10`: `7`; plus `3` literal path references inside `docs/submission-readiness-audit.md`).
  - Codex's exported logs (`ai-logs/05`, `06`, `07`) contain `0` Windows username paths.
- **Assessment & Safe Handling**:
  - None of these strings expose credentials, PII, or holdout answers.
  - Because `ai-logs/01`–`04` and `08` are already committed in Git history (and Git history rewrites are prohibited prior to user review), and altering `ai-logs/` indiscriminately risks corrupting authentic session provenance, historical logs were preserved unmodified and this non-secret Windows path finding is documented openly for optional pre-publication sanitization (`C:\Users\anant\...` -> `<workspace-root>/...`) if desired before making the repo public.

---

## 4. Starter-Kit Attribution & Redistribution Verification

- Inspected root directory, `mock-tools/`, `eval/`, `schema/`, `BRIEF.md`, and `README.md`:
  - No separate `LICENSE` or `NOTICE` file restricts repository redistribution in the starter kit.
  - [BRIEF.md](../BRIEF.md) (line 64) explicitly instructs participants to submit all work in **one public GitHub repository** linked on the submission form, retaining Trackaroo attribution cleanly in `README.md` (`Trackaroo Round 2 starter kit: Service Desk Agent`).

---

## 5. Verdict for Public GitHub Publication

- **Security Gate**: **PASS** (`0` real API tokens, DB credentials, bearer headers, or private holdout files tracked anywhere in working tree or Git commit history).
- **Pre-Push Action Required**: Ensure Codex's M5B/M5C files (`web/`, `workspace/`, `scripts/`, updated `docs/`, `eval/reports/official_run_01.json`, `results.json`) plus our submission docs (`DECISIONS.md`, `README.md` finalized from `docs/final-readme-draft.md`) are staged cleanly via scoped `git add` commands and verify `.env` / `eval/ai_reference_labels/` remain excluded before `git push`.
