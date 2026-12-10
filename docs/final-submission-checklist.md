# GaadiDesk (Trackaroo Service Desk Agent) — Final Submission Checklist

> **Deadline Rule (`BRIEF.md`)**: *"Submit through the Google Form: your SST email, your public repo link, and your live URL. Everything else goes in the repo, and we only read commits made before the deadline."*
>
> **Status Legend**: `[x] Complete` | `[ ] Pending / In Progress` | `[~] Implemented, Pending Final Verification`

---

## 1. Required Assignment Deliverables (`BRIEF.md` & `README.md`)

| Deliverable | Expected Path / Target | Status | Verification Command / Check |
|---|---|---|---|
| **Agent Backend & Dockerfile** | `agent/`, `agent/Dockerfile`, `docker-compose.yml` | `[x]` | Frozen V1 candidate `8d9239a` unchanged (`git diff -- agent` clean) |
| **`POST /process` Strict Contract** | `agent/app/schemas/official.py`, `agent/app/main.py` | `[x]` | `pytest agent/tests/unit/test_official_schemas.py` (`0` schema violations in Official Run 1) |
| **Evaluation Harness & Root `results.json`** | `eval/`, root `results.json` | `[x]` | SHA-256 `0fb6ffe4...717532` matches `official_run_01.json` 5 scorer keys |
| **Arch & Trade-off Summary (`<= 1p`)** | `DECISIONS.md` (repo root) | `[x]` | Created & verified concise one-page engineering summary |
| **Sanitized AI Logs** | `ai-logs/01` .. `ai-logs/11` | `[x]` | Scrubbed via `scripts/export_ai_logs.py` (`0` real API/DB secrets) |
| **Final README Integration** | Root `README.md` | `[x]` | Updated with GaadiDesk overview, Railway/Vercel/Neon topology, tests & evals |
| **Landing Page (`/`) & Advisor Cockpit (`/app`)** | `web/` + `workspace/` | `[x]` *(local)* | `102/102` Python 3.12 tests, `5/5` Postgres 18.3 tests, prod webpack build, `3/3` prod Chrome E2E across 4 viewports (`0` Gemini calls; dev Playwright rerun timed out on worker shutdown) |
| **Hosted Live Deployment (`/`, `/app`, Backend API)** | Vercel + Railway + Neon + Gemini *(Render excluded)* | `[ ]` | Codex owns live deployment & hosted acceptance testing |
| **Public GitHub Push Before Deadline** | `https://github.com/Anant-vj/gaadidesk` (`main`) | `[ ]` | Blocked on repo creation (`gh` missing, MCP PAT `403`, Chrome DevTools inactive); local `main` clean & ready to push |
| **Google Form Submission** | SST email + public repo URL + live URL | `[ ]` | Submit after live URL and public repo push pass every check |

---

## 2. Pre-Push Technical Verification Commands

1. **Docker Compose Grader Simulation (Zero Frontend / External DB)**:
   ```bash
   LLM_PROVIDER=gemini LLM_MODEL=gemini-3.5-flash-lite LLM_API_KEY="<key>" \
     docker compose up --build -d
   curl http://localhost:8000/health
   curl http://localhost:8000/ready
   ```
   - Confirm `ready` shows `"workspace_db": "disabled"` (or `"skipped"`), port `8000` serves `POST /process`, and port `8081` serves `mock-tools`.
2. **Offline Agent + Mock-Tools + Workspace Suites (`0` LLM Quota Used)**:
   ```bash
   .venv\Scripts\python.exe -m pytest agent/tests mock-tools/tests workspace/tests
   ```
3. **Full GaadiDesk Runtime & Postgres Check**:
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/verify-gaadidesk-runtime.ps1
   ```
4. **Root `results.json` Match Check**:
   ```bash
   python -c "import json; r=json.load(open('results.json')); o=json.load(open('eval/reports/official_run_01.json'))['official_score']; print({k: r[k]==o[k] for k in ['intent_f1','field_accuracy','escalation_recall','avg_llm_calls','avg_tokens']})"
   ```
   - Must print all `True`.

---

## 3. Public Repository Security & Fresh-Clone Gate

- [x] `0` leaked credentials across Git history (`git log --all -p`), tracked files, and audit docs.
- [x] `.env`, `eval/holdout_labels/`, `eval/ai_reference_labels/`, `eval/outputs/`, `web/node_modules/`, `web/.next-verify/`, `workspace/.preview/` confirmed ignored via `git check-ignore`.
- `[x]` Non-secret local OS path references (`C:\Users\<user>`) sanitized cleanly across `ai-logs/01..04, 08..11` without fabricating or altering authentic log meaning.
- [ ] Fresh clone test in an empty directory (verifies zero reliance on untracked `.env`, `.venv`, or local SQLite DBs):
  ```bash
  git clone <public-repo-url> trackaroo-fresh-check && cd trackaroo-fresh-check
  test ! -f .env && test ! -d eval/ai_reference_labels && test -f results.json && test -f DECISIONS.md
  ```

---

## 4. Hosted Demo & Browser Verification Checklist (`/` & `/app`)

- [ ] **Landing Page (`/`)**: Loads cleanly over HTTPS (`0` console/5xx errors); clear GaadiDesk value proposition; working CTA routing cleanly into `/app` or live interactive demo.
- [ ] **Service Advisor Cockpit (`/app`)**: Non-technical plain-English UI (status, "Why?" evidence highlights, editable reply draft, human handover toggle, paused-sales indicator, LLM call/token meter); responsive across desktop (`1366×768` / `1440×900`) and mobile (`390×844`).
- [ ] **Live Smoke Test (Spend minimal ~1–2 requests only if needed)**: Submit 1 synthetic WhatsApp thread in live `/app` -> verify strict schema processing, ticket creation on isolated demo tools, and persisted workspace state without breaking if rate-limited (`429`).

---

## 5. Final Git & Google Form Handoff

- [x] Scoped implementation commits (`65bf385` eval, `3b5b1e2` design, `0dbea1f` web, `78f5fa4` workspace) + final docs & sanitized AI logs committed cleanly on `main`.
- [ ] Merge Codex's verified live hosted URLs, final screenshots, and deployment session log once live deployment passes (`<= 11:59 AM IST Dec 10`).
- [ ] Submit Google Form with:
  1. SST email
  2. Public GitHub repository URL (confirming latest pre-deadline commit hash matches)
  3. Live URL serving both `/` (landing page) and `/app` (cockpit)
  4. Exact model configuration: `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite`

---

## 6. Explicitly Non-Blocking Optional Items *(Do NOT Block Submission)*
- `[ ]` V2 prompt/context/verifier optimization (`exp/v2-efficiency`, post-reset only)
- `[ ]` Official Repeated Runs 2 & 3 (`--run 2`, `--run 3`, blocked by pre-reset daily quota)
- `[ ]` Human-annotated 40-thread holdout (`eval/holdout_labels/`, `0/40`; replaced by disclosed AI-reference `holdout_ai_ref_01`)
