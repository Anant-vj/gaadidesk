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
| **Sanitized AI Logs** | `ai-logs/01` through `ai-logs/14` | `[x]` | Includes repository publication, Codex hosted deployment (`13`), and final release log (`14`) |
| **Final README Integration** | Root `README.md` | `[x]` | Updated with GaadiDesk overview, Railway/Vercel/Neon topology, tests & evals |
| **Landing Page (`/`) & Advisor Cockpit (`/app`)** | `web/` + `workspace/` | `[x]` *(local)* | `102/102` Python 3.12 tests, `5/5` Postgres 18.3 tests, prod webpack build, `3/3` prod Chrome E2E across 4 viewports (`0` Gemini calls; dev Playwright rerun timed out on worker shutdown) |
| **Hosted Live Deployment (`/`, `/app`, Backend API)** | [Landing](https://gaadidesk.vercel.app/) · [Advisor desk](https://gaadidesk.vercel.app/app) · [Health](https://lucky-courage-production-23d4c482.up.railway.app/health) | `[x]` | Railway and Neon verified against one fresh booking and one safety escalation. [Deployment evidence](../ai-logs/13-deployment-codex.md) |
| **Public GitHub Repository** | [Anant-vj/gaadidesk](https://github.com/Anant-vj/gaadidesk) | `[x]` | Public `main` live at `a8416e3eec5046612edcdf4e02c917149a88a4ec`; final deployment docs staged in subsequent commit |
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
- [x] Non-secret local OS path references (`C:\Users\<user>`) sanitized cleanly across `ai-logs/01..04, 08..14` without fabricating or altering authentic log meaning.
- [ ] Fresh clone test in an empty directory (verifies zero reliance on untracked `.env`, `.venv`, or local SQLite DBs):
  ```bash
  git clone <public-repo-url> trackaroo-fresh-check && cd trackaroo-fresh-check
  test ! -f .env && test ! -d eval/ai_reference_labels && test -f results.json && test -f DECISIONS.md
  ```

---

## 4. Hosted Demo & Browser Verification Checklist (`/` & `/app`)

- [x] **Landing Page (`/`)**: HTTP `200` over HTTPS ([gaadidesk.vercel.app](https://gaadidesk.vercel.app/)); desktop (`1366×768`) & mobile (`390×844`) views verified in connected Chrome; saved-example fallback verified.
- [x] **Service Advisor Cockpit (`/app`)**: HTTP `200` ([gaadidesk.vercel.app/app](https://gaadidesk.vercel.app/app)); draft reload persistence, cross-session HTTP `404` isolation, reset isolation, and desktop (`1280×720`) & mobile (`390×844`) views verified *(note: one API reset returned `503` though Neon committed; separate browser reset succeeded; automated hosted Playwright & cold-start timing not executed)*.
- [x] **Live Smoke Test**: Verified `GD-0001` booking (`GD-19-morning`, 1 slot consumed) & `GD-0002` `safety_risk` escalation in Neon (`3` Gemini calls, `9,821` tokens, `0` retries, `414/500` AI Studio used, persistent `16`-req cap).

---

## 5. Final Git & Google Form Handoff

- [x] Scoped implementation commits (`65bf385`, `3b5b1e2`, `0dbea1f`, `78f5fa4`, `cfbf24b`, `d98acc7`, `a8416e3`) + final deployment docs & AI logs committed cleanly on `main`.
- [x] Final deployment documentation and authentic deployment session logs committed cleanly before 11:59 AM IST on December 10.
- [ ] Push final documentation commit to `origin/main` (if not pushed automatically due to sandbox proxy TLS) and submit Google Form before `11:59 AM IST` with:
  1. SST email
  2. Public GitHub repository URL (confirming latest pre-deadline commit hash matches)
  3. Live URL serving both `/` (landing page) and `/app` (cockpit)
  4. Exact model configuration: `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite`

---

## 6. Explicitly Non-Blocking Optional Items *(Do NOT Block Submission)*
- `[ ]` V2 prompt/context/verifier optimization (`exp/v2-efficiency`, post-reset only)
- `[ ]` Official Repeated Runs 2 & 3 (`--run 2`, `--run 3`, blocked by pre-reset daily quota)
- `[ ]` Human-annotated 40-thread holdout (`eval/holdout_labels/`, `0/40`; replaced by disclosed AI-reference `holdout_ai_ref_01`)
