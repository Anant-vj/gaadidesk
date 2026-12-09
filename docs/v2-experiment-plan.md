# V2 Quota-Aware Experimentation & Isolation Plan (Read-Only Proposal)

> Defines the zero-waste engineering workflow, validation integrity safeguards, quota math, isolation rules, and promotion criteria should you approve building a V2 candidate later. **No V2 code or live API calls have been executed.**

---

## 1. Current Gemini Free-Tier Budget Reality (Dec 10, 03:19 IST)

| Quota Line Item | Value | Source / Assumption |
|---|---:|---|
| **Daily Limit (`gemini-3.5-flash-lite`)** | `500 RPD` | Confirmed via signed-in AI Studio (`15 RPM`, `250K input TPM`) |
| **Estimated Consumed So Far** | `~411` (`354` pre-holdout + `57` in `holdout_ai_ref_01`) | Arithmetical estimate from `01:38 IST` balance + passive HTTP hooks |
| **Estimated Remaining Today** | `~89` | Subject to any concurrent Codex verification checks |
| **Protected Reserve (Codex 5B/5C & Deployment)** | `-30` | Hard requirement (`RESERVE = 30`) |
| **Usable Experimental Headroom Before Reset (1:30 PM IST Dec 10)** | **`~59` requests** | Insufficient for V2 validation + 60-thread official reevaluation |

### Mandatory Quota Feasibility Verdict
Running a rigorous V2 cycle requires:
1. Targeted 10–15 thread dev diagnostic comparison: `~12–18` requests
2. Fresh independent sealed synthetic validation (`25–30` threads × 2 candidates V1 & V2): `~60–80` requests
3. Full Official `60`-thread reevaluation (`dev/labelled/`, default chaos) to regenerate `results.json` honestly: `~65–102` requests
- **Total Required**: **`~137–200` requests** (vs **`~59` usable requests** remaining before the `1:30 PM IST` reset, *after* the `11:59 AM IST` submission deadline).
- **Recommendation**: **Retain frozen V1 (`8d9239a0f25a6b0eefa4b295196298928f6e1a9c`) as the verified submission candidate.** Do not spend the `~59` usable requests on partial experiments that cannot complete full official validation cleanly or risk Codex's `30`-request reserve. Only run live V2 experiments after quota resets or in a post-submission evaluation window.

---

## 2. Evaluation Integrity & Fresh Synthetic Validation Strategy

Because all `60` `dev/labelled/` threads and `40` `dev/unlabelled/` supplemental holdout threads (`D061–D100`) now have inspected aggregate metrics/disagreements:
- **Zero Holdout Editing**: Never modify `eval/ai_reference_labels/`, `eval/reports/holdout_ai_ref_01.json`, `results.json`, or `official_run_01.json`.
- **Full Disclosure**: Any V2 candidate informed by this audit must explicitly disclose in `DECISIONS.md` and `docs/` that aggregate findings from `official_run_01` and `holdout_ai_ref_01` influenced prompt/verifier design.
- **Fresh Sealed Synthetic Challenge Suite (`eval/synthetic_challenge_v2/`)**:
  1. Generate `25–30` fresh synthetic dealership conversations **derived strictly from `schema/thread.schema.json`, `BRIEF.md`, and mock-tools physics** — **never copying or paraphrasing `D001–D100`**.
  2. Cover crisp boundary tests across: workshop location/towing (`other`) vs `status_query` (`open_job`) vs polite post-service `complaint`; replacement parts (`battery`/`brake pads`) & past family purchases vs active customer `sales_lead`; Devanagari/Hinglish multi-turn slot changes; multi-vehicle ambiguity; Sunday/out-of-range slots; mixed injection + service asks.
  3. Author and SHA-256-seal gold labels **independently before running inference** (explicitly disclosing human vs AI authoring).
  4. Run **both frozen V1 (`8d9239a`) and candidate V2** head-to-head on the exact same isolated mock-tools setup.

---

## 3. Isolated V2 Development & Rollback Plan (If Approved Later)

- **Branch / Worktree Isolation**: Create `git worktree add ../trackaroo-v2 -b exp/v2-efficiency 8d9239a0f25a6b0eefa4b295196298928f6e1a9c` (or rebase onto final merged `main` only after Codex's M5B/M5C commits land, verifying zero conflicts with `workspace/api.py`'s `EngineResult` contract). Keep `main` (`8d9239a` intelligence + `results.json`) untouched until promotion gates pass.
- **Exact Affected Modules (Only 6 Core Files + Unit Tests)**:
  1. `agent/app/llm/prompts.py` (compact rules + crisp intent hierarchy + compact dynamic formatting)
  2. `agent/app/llm/schema.py` (drop unused nested bloat `superseded_dates` object list -> `superseded_msg_ids: list[str]`, tighten output prose)
  3. `agent/app/llm/verifier.py` (remove redundant `deterministic_injection_detected` / spurious trigger noise; switch Pass 2 to targeted micro-audit)
  4. `agent/app/llm/adapter.py` + `agent/app/pipeline/engine.py` (wire targeted Pass 2 micro-prompt + track failed-attempt `tokens_estimated` cleanly if appropriate)
  5. `agent/app/pipeline/hybrid.py` (`KNOWN_MODEL_ALIASES` canonicalization for unregistered vehicles + `superseded_msg_ids` reconstruction)
  6. `agent/app/pipeline/fallback.py` + `reply.py` (`caps >= 3` acronym safety, non-service `other` fallback refinement, deterministic reply coverage)
- **Compatibility with Codex Workspace (`workspace/api.py`)**: Keep `ServiceDeskEngine.process_thread()` signature, `TicketOutput`, and `AdvisorMetadata` (`reply_draft`, `evidence_spans`, `superseded_slots`, `next_step_summary`) 100% backward-compatible.
- **Separate Experiment Artifacts**: Store under `eval/reports/v2/` and `eval/outputs/v2_*` (never overwriting `official_run_01.json` or `results.json` unless promotion criteria pass cleanly).

---

## 4. Staged Execution Schedule & Promotion Gates

| Stage | Dataset / Scope | Expected Requests | Worst-Case Requests | Pass / Gate Criteria |
|---|---|---:|---:|---|
| **Stage 0 (Offline)** | Full `agent/tests` (`78` + new V2 unit/security tests, including co-occurring field regressions for Pass 2 pruning), `mock-tools/tests` (`19`), offline token/payload regression script, `workspace/tests` (`5`) | **`0`** | **`0`** | `100%` pass; reconstructed static+dynamic payload `<= ~1,800` input tokens/call (unvalidated analytical threshold); zero schema/security invariants relaxed |
| **Stage 1 (Smoke / Ablation)** | `15` targeted exposed `dev_tune_40` threads (covering intent boundaries, confirmed bugs `D037`/`D038`, Pass 2 trigger ablation on co-occurring fields, injections) | `17` | `25` | `>= V1` accuracy, `<= 1.15` calls/thread, `< 2,300` avg tokens (unvalidated target), `0` schema/booking errors |
| **Stage 2 (Fresh Head-to-Head)** | `25–30` sealed fresh synthetic challenge threads (V1 vs V2 under same seed/chaos) | `65` | `85` | **Mandatory**: V2 beats or ties V1 on `intent_f1` & `lead_precision`, maintains `100%` `escalation_recall` & `injection_detection_rate`, reduces `avg_tokens` by `>= 35%` (`< 2,600`) |
| **Stage 3 (Official Promotion Run)** | Full `60`-thread `dev/labelled/` under default unseeded chaos via `evaluate_frozen.py` | `66` | `102` | `avg_tokens < 3,000` (meaningful `< 4,000` margin), `intent_f1 >= 0.968`, `field_accuracy >= 0.962`, `escalation_recall = 1.0`, `0` dup/miss/schema/forbidden |

### Promotion & Immediate Rollback Criteria
- **Promote V2 (`results.json` + branch merge)** ONLY if Stages 0–3 all complete cleanly within quota and V2 strictly beats V1 on efficiency (`avg_tokens < 3,000`, `avg_llm_calls <= 1.25`) while matching or exceeding Official Run 1 accuracy and preserving `0` operational/safety violations.
- **Instant Rollback**: Retain/revert `agent/` + `docker-compose.yml` to frozen `8d9239a0f25a6b0eefa4b295196298928f6e1a9c` if ANY regression occurs in `escalation_recall < 1.0`, `booking_accuracy`, `injection_detection_rate < 1.0`, `schema_invalid > 0`, `duplicate_tickets > 0`, or if quota runs short before Stage 3 finishes.
