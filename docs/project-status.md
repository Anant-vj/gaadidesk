# Project Status

> Single factual status ledger. Experiments or code tasks are marked complete **only** after execution and verification.

- **Current phase**: GaadiDesk Milestones 5B and 5C are deployed on Vercel, Railway, and Neon. The independent holdout awaits human annotation. Official Run 1 remains the submission run.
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

1. **Gemini quota for the evaluation project**: The last verified AI Studio limits were `15 RPM / 250,000 input TPM / 500 RPD` for `gemini-3.5-flash-lite`. The supplemental run's updated estimate is recorded in section 6. A fresh dashboard count is required before inference. The grader's quota remains unknown.
2. **Untested Cross-Tier Groq Ablation (`gpt-oss-20b` + `strong=120b`)**: Blocked by `openai/gpt-oss-120b` reaching Groq's `200K TPD` daily cap (which independently disqualifies Groq from ~200 hidden threads).
3. **Hosted runtime**: Railway built the reviewer container and serves the production health endpoint. A separate hosted cold-start timing measurement remains pending.
4. **Remaining evaluation**: Human annotation and the frozen independent 40-thread evaluation. Official Run 1 remains the designated submission run. A second official run is on hold.

## 3. Milestone 4 transition

- **Frozen HEAD**: `8d9239a0f25a6b0eefa4b295196298928f6e1a9c`. The official runner fingerprints a Git archive of the frozen sources, evaluator, schemas, tool fixtures and pinned dependencies, and records the runtime configuration for each run.
- **Designated official evaluation**: `official_run_01` scored all 60 exposed labelled practice threads with unseeded official chaos and verified all 60 committed tickets. Intent F1 was 0.9682, official field accuracy 0.9621, escalation recall 1.0, average model attempts 1.7 and average accounted tokens 3979.47. There were zero duplicate or missing tickets, schema errors or forbidden bookings. Root `results.json` contains the full precision values. See the [Milestone 4 evaluation report](../eval/reports/milestone-4.md).
- **Independent holdout**: All 40 original SHA-256 hashes verified. Human-only annotation and sealing are ready via the [local guide](holdout-annotation.md).
- **Runtime**: 78 agent and 19 original mock-tools tests passed in local Python 3.14.3 using an in-process event loop for the Windows sandbox. Milestone 3B recorded the Compose/Python 3.12 smoke test. Milestone 5 below records the later full 3.12 regression.
- **Product preparation**: Cockpit interaction priorities, workspace API dependencies and session isolation are documented in [Milestone 5 preparation](milestone-5-preparation.md).

## 4. Milestone 5A design review

The signed-in Trackaroo Gemini console was checked on December 10 IST before the supplemental run. Flash Lite showed **354/500 daily requests used**, **13/15 peak RPM** and **34.91K/250K peak input TPM** for the active quota window. See section 6 for later accounted use. The 40 original input byte hashes match. Human annotation is the gating input for the independent evaluation. Official Run 1 and its root submission file passed the byte-identity check.

The holdout supervisor uses the original scorer and frozen provider path. A local observer records attempts and statuses, and loopback tooling snapshots committed tool state at completed thread boundaries. Synthetic checks exercised a 429 pause, exact workload and tool checkpoint, same-credential resume, and the protected reserve. [Human runbook](holdout-annotation.md)

**Ready for product review.** GaadiDesk is the recommendation. [Identity and implementation plan](product-design.md) · [Design system](design-system.md) · [Cockpit UX](cockpit-ux.md) · [Landing page](landing-page-design.md) · [Workspace API](workspace-api-contract.md) · [Session isolation](demo-isolation.md) · [Local visual review](design-review.html)

The design preview uses synthetic examples and local interactions. Anchors, JavaScript and six text contrast pairs passed source checks. The managed browser blocked the original `file:` navigation. See section 5 for later review on a loopback server. Use the normal PowerShell launch path for the sealed holdout once the reviewer has validated it and quota is confirmed.

### Local Git checkpoint

No `.git/index.lock` or concurrent Git command was present at inspection. The repository assigns full access to the local owner, while the Codex sandbox group has read/execute access on `.git`. This explains the prior index lock creation error. Run from the repository root in normal local PowerShell. The first commit is evaluation work, including the earlier Run 1 artifacts. The second is the product design package. The scoped Git attributes preserve the two official JSON files' original line endings when staged and checked out.

```powershell
if (git diff --cached --name-only) { throw 'Review already staged changes first.' }
git add -- .gitattributes
if ($LASTEXITCODE -ne 0) { throw 'Official artifact attributes could not be staged.' }
git add -- results.json eval/reports/frozen_candidate_m4.json eval/reports/milestone-4.md eval/reports/official_run_01.json ai-logs/05-milestone4-codex.md docs/evaluation-plan.md docs/holdout-annotation.md docs/model-selection.md scripts/annotate_holdout.py scripts/evaluate_frozen.py scripts/evaluation_checks.py scripts/holdout_control.py scripts/holdout_runtime.py
if ($LASTEXITCODE -ne 0) { throw 'Evaluation staging failed.' }
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Inspect the staged evaluation diff.' }
git diff --cached --stat
git commit -m "eval: preserve Run 1 and prepare independent holdout"
if ($LASTEXITCODE -ne 0) { throw 'Evaluation commit failed.' }

git add -- docs/implementation-roadmap.md docs/project-status.md docs/milestone-5-preparation.md docs/product-design.md docs/design-system.md docs/cockpit-ux.md docs/landing-page-design.md docs/workspace-api-contract.md docs/demo-isolation.md docs/design-review.html ai-logs/06-milestone5a-codex.md
if ($LASTEXITCODE -ne 0) { throw 'Product design staging failed.' }
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Inspect the staged product design diff.' }
git diff --cached --stat
git commit -m "design: document GaadiDesk product and workspace contracts"
git status --short --branch
```

## 5. Milestones 5B and 5C

- The approved GaadiDesk frontend renders the landing page, scenario simulator and advisor desk. The browser connects through a same-origin Next.js broker to a separate FastAPI workspace. Each review session owns its drafts, queue actions, synthetic tickets, and workshop capacity. The grading inputs, schema, provider settings and evaluator have no byte changes from the selected candidate.
- A production webpack build succeeded. All three Chrome tests passed on the owner's local preview and again on an isolated production preview using the current companion on Python 3.12.13. Both routes were checked at 1366×768, 1280×720, 1440×900 and 390×844 with screenshots. Browser checks covered Hindi evidence in both directions, a draft after reload, assignment and handover, summary download, sales follow-up, queue filters, reset and saved-example fallback. Keyboard selection is included in the suite. A connection-time selection race was repaired during browser review.
- The full local regression with the pinned runtime dependencies on Python 3.12.13 passed all 102 tests. The five companion tests also passed on disposable native PostgreSQL 18.3. They cover direct broker refusal, cross-session denial, expiry, draft and handover persistence after restart, provider degradation via an injected response, retry after a commit, and concurrent last-slot booking. The PostgreSQL process shut down after testing. Hosted cold-start verification remains in the [deployment checklist](deployment-gaadidesk.md).
- The 40 source hashes match. Human annotation is `0/40`, beginning with `D061`. Official Run 1's root submission JSON, run summary and official score are byte-identical. GaadiDesk verification used zero Gemini requests. The parallel supplemental evaluation is accounted for separately. See the [holdout guide](holdout-annotation.md) for human review, validation and sealing.

### Implementation commits

The managed environment cannot create the Git index lock. After the two checkpoint commits above, run the following in the repository root using normal PowerShell. `workspace/.preview`, Next output, browser captures, npm modules and private annotation files are ignored.

```powershell
if (git diff --cached --name-only) { throw 'Review already staged changes first.' }
git add -- web/.env.example web/.gitignore web/AGENTS.md web/e2e web/next.config.mjs web/package.json web/package-lock.json web/playwright.config.ts web/postcss.config.mjs web/src web/tsconfig.json
if ($LASTEXITCODE -ne 0) { throw 'Frontend staging failed.' }
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Inspect the staged frontend diff.' }
git commit -m "feat(web): build GaadiDesk landing and advisor workflows"
if ($LASTEXITCODE -ne 0) { throw 'Frontend commit failed.' }

git add -- workspace scripts/start-gaadidesk.ps1 scripts/verify-gaadidesk-runtime.ps1 docs/deployment-gaadidesk.md ai-logs/07-milestone5bc-codex.md
if ($LASTEXITCODE -ne 0) { throw 'Workspace staging failed.' }
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Inspect the staged workspace diff.' }
git commit -m "feat(workspace): persist isolated reviewer demo sessions"
git status --short --branch
```

## 6. Blinded AI-annotated supplemental evaluation

Antigravity finished `holdout_ai_ref_01` at `62af3cf` using the frozen candidate and the original scoring and tool paths. Separate Antigravity AI sessions labelled `D061`–`D100` before the candidate predictions were generated. The labels were validated and sealed before inference. A second AI pass adjudicated 13 cases. These are agreement estimates against AI-generated references. Annotators shared workspace read permissions, and no human verified the reference answers. The official labelled development set and the supplemental set differ in both cases and reference provenance, so the differences describe observed agreement under two protocols. Human evaluation requires a fresh reviewer who has seen neither the AI references nor per-thread candidate outputs or disagreements. [Supplemental report](supplemental-ai-holdout.md) · [Committed metrics](../eval/reports/holdout_ai_ref_01.json)

| Metric | AI-annotated reference, 40 threads | Difference from Official Run 1 |
| --- | ---: | ---: |
| Intent macro F1 | 0.8023 | −0.1659 |
| Scorer-adjusted field agreement | 0.9682 | +0.0061 |
| Raw field agreement | 0.9659 | +0.0053 |
| Booking agreement | 0.9500 | −0.0167 |
| Escalation recall / precision | 1.0000 / 1.0000 | 0 / 0 |
| Sales lead recall / precision | 1.0000 / 0.8571 | +0.0909 / −0.0519 |
| Injection detection | 1.0000 | 0 |
| Average Gemini attempts | 1.425 | −0.275 |
| Average accounted tokens | 4,343.075 | +363.608 |
| Median / p95 latency | 10.259 s / 21.497 s | −1.255 s / −12.904 s |

The supplemental report records 40/40 authoritative committed tickets and 7/7 positive sales outputs with verbatim customer evidence. It reports zero duplicate or missing tickets, schema failures, forbidden bookings or execution-state mismatches. All seven transient HTTP 503s recovered, with 50 HTTP 200 responses, zero HTTP 429s and zero attempts without a response. The frozen ticket accounting recorded 156,878 prompt tokens and 16,845 completion tokens, totalling 173,723. The attempt accounting includes retries and ten successful secondary-verification calls.

After the 57 observed Gemini attempts, a refreshed AI Studio dashboard on December 10 IST showed **411/500 used** for Gemini 3.5 Flash Lite, with **13/15** peak RPM and **34.91K/250K** peak input TPM. That leaves **89 requests**, of which **30 are reserved** for deployment verification and **59** are available before that reserve. Recheck the dashboard immediately before any live inference. Human label progress is still `0/40`, so the sealed human evaluation and its generalization results remain pending. No new official evaluation was started, and the frozen grading tree and Official Run 1 hashes match the originals.

## 7. Hosted deployment verification

The December 10 production deployment ran from public `main` at `a8416e3eec5046612edcdf4e02c917149a88a4ec`. The Railway reviewer service uses one trial replica and a dedicated Neon Free PostgreSQL database. Production enabled the frozen Gemini model with a persistent 16-request app cap. Both public Vercel routes returned HTTP 200, Railway health passed, and a direct workspace call without the broker returned HTTP 404. [Landing](https://gaadidesk.vercel.app/) · [Advisor desk](https://gaadidesk.vercel.app/app) · [Workspace health](https://lucky-courage-production-23d4c482.up.railway.app/health)

Two fresh synthetic cases produced one booked ticket with exactly one slot reserved and one safety escalation with an open ticket and no reservation. Neon independently confirmed both records. The cases consumed three Gemini requests and 9,821 reported tokens with zero retries. The refreshed AI Studio dashboard showed **414/500 used and 86 remaining** for `gemini-3.5-flash-lite`. Hosted draft persistence, cross-session denial, isolated reset, and saved-example fallback were verified. One broker reset request returned HTTP 503. Neon confirmed that the reset committed, and the separate browser reset succeeded. These checks are hosted smoke tests. The evaluation results remain in sections 3 and 6. [Deployment guide](deployment-gaadidesk.md) · [Deployment session log](../ai-logs/13-deployment-codex.md)
