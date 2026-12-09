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
| **Final README Integration** | `README.md` (drafted in `docs/final-readme-draft.md`) | `[ ]` | Merge approved sections from `docs/final-readme-draft.md` into `README.md` cleanly |
| **Landing Page (`/`) & Advisor Cockpit (`/app`)** | `web/` + `workspace/` | `[~]` | Codex local webpack build + 3 Playwright E2E + 5 workspace tests ran locally; uncommitted locally |
| **Hosted Live Deployment (`/`, `/app`, API)** | Vercel + Render + Neon (`docs/deployment-gaadidesk.md`) | `[ ]` | Deploy live services & run smoke checks below |
| **Public GitHub Push Before Deadline** | Public GitHub repository (`main`) | `[ ]` | Stage scoped deliverables cleanly, push, and test fresh anonymous clone |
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
- [ ] Review optional non-secret path cleanup (`C:\Users\anant` references inside `ai-logs/01..04, 08..11`) before making repo public, without altering historical meaning.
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

- [ ] Commit final scoped documentation + Codex `web/` + `workspace/` + `results.json` changes **before submission deadline** (`git add` scoped paths only — never commit `.env` or `eval/ai_reference_labels/`).
- [ ] Confirm GitHub repository visibility is **Public** (verify incognito/unauthenticated clone works).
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
