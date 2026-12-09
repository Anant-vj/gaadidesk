# Evaluation Plan & Dataset Governance

> Implements [ADR-005](architecture-decisions.md) and layered testing from [ADR-009](architecture-decisions.md). Preserve `eval/run_dev.py`, `eval/score.py`, and `mock-tools` defaults unchanged.

## 1. Dataset Inventory & Exposure Disclosure

| Partition | Source Path | Count | Exposure Status | Permitted Usage |
|---|---|---|---|---|
| **Tuning Slice (`dev_tune_40`)** | `dev/labelled/` (IDs in [dataset-partition.json](dataset-partition.json)) | 40 | **Exposed Development Material**: All 60 label summaries inspected in Phase 0; 7 full threads inspected (`D001, D014, D026, D039, D045, D046, D051`) pinned here. | Prompt engineering, few-shot selection, error analysis, model selection, verification trigger tuning. |
| **Exposed Labelled Sanity (`dev_labelled_sanity_20`)** | `dev/labelled/` (IDs in [dataset-partition.json](dataset-partition.json)) | 20 | **Partially Exposed**: Label summaries/notes inspected in Phase 0; full message texts NOT read. **Must NOT be represented as untouched validation.** | Milestone regression & generalization sanity checks within the labelled dev pool. |
| **Blind Holdout (`blind_holdout_40`)** | `dev/unlabelled/threads/` (`D061–D100`) | 40 | **Strictly Unopened (`0` threads read)**: Verified via SHA-256 manifest in [dataset-partition.json](dataset-partition.json). | Final out-of-sample generalization evaluation after freezing code, prompts, model config, and policies. |

## 2. Stratified Partition Balance (`dataset-partition.json`)

Verified distribution across `dev_tune_40` / `dev_labelled_sanity_20`:
- All 9 intents represented in both slices (`cancel`, `complaint`, `insurance_renewal`, `other`, `payment_query`, `pickup_drop`, `reschedule`, `service_booking`, `status_query`).
- All 3 escalation reasons covered (`dev_tune_40`: 3 `angry`, 2 `legal_threat`, 1 `safety_risk`; `dev_labelled_sanity_20`: 1 `angry`, 1 `legal_threat`, 1 `safety_risk`).
- Hidden leads (`10` tune / `1` sanity), prompt injections (`2` tune / `4` sanity), and `acceptable_abstain` (`2` tune / `1` sanity).

## 3. Blind Human Annotation Protocol (`dev/unlabelled/threads/`)

1. **Timing**: Performed **only after** implementation, prompts, thresholds, and model selection are frozen—or strictly before any agent inference runs on `dev/unlabelled/threads/` (never inspect model predictions first).
2. **Independence**: Human annotator reads raw thread + queries read-only customer/slot context per written annotation guidelines grounded strictly in `schema/ticket.schema.json`. **Never** run the candidate model or an LLM judge to auto-generate holdout ground truth.
3. **Storage**: Store holdout gold labels in a private/local annotation path (e.g., `eval/holdout_labels/`, separate from runtime code and prompts) and record git/SHA-256 verification.
4. **Disclosure Rule**: Run the frozen candidate **once** on `blind_holdout_40`. If any fix is subsequently motivated by holdout failures, disclose explicitly in `DECISIONS.md` and internal reports that the holdout is no longer untouched.

## 4. Official `results.json` & Internal Reporting Rules

- **Official Submission Metric File (`results.json`)**:
  - Generated using untouched `eval/run_dev.py` + `eval/score.py --json` over all `60` `dev/labelled/` threads against `mock-tools` with **default chaos settings** (`FAILURE_RATE=0.15`, `MIN_DELAY_MS=1000`, `MAX_DELAY_MS=3000`, no cherry-picked `SEED`, no `/admin/*` shortcuts inside the agent).
  - Pre-committed protocol: run a fixed 3-run reproducibility check (resetting via `/admin/reset` between runs) using the exact final grading `LLM_PROVIDER` + `LLM_MODEL` config; publish the pre-designated official run (e.g., Run 1 or median run—pre-specified before seeing scores, never max-cherry-picked) to root `results.json`, and log all 3 runs' variance internally.
- **Milestone 3 Tuning Harness (`scripts/benchmark_tune.py`)**:
  - Spawns isolated `mock-tools` + `agent` subprocesses on dedicated local ports (`18082`/`18002`) strictly for `dev_tune_40` or `dev_labelled_sanity_20`, maps provider-specific dev credentials to child `LLM_API_KEY` (never leaking provider dev keys into the child process), verifies actual live inference (`threads_with_live_llm` / `agent.log` scan, refusing silent fallback passes unless `--allow-offline`), runs `eval/run_dev.py` + `eval/score.py --json`, and writes structured reports under `eval/reports/` without opening `dev/unlabelled/` or touching root `results.json`.
  - Prompt calibration (`prompts.py` v1→v4) was conducted exclusively on `dev_tune_40`. `dev_labelled_sanity_20` remains untouched during prompt tuning and `blind_holdout_40` (`dev/unlabelled/threads/`) remains `40/40` unopened (`0` SHA-256 changes).
- **Internal Evaluation Reports (`eval/reports/`, separate from `results.json`)**:
  - Track repeated-run stability (`intent_f1`, `field_accuracy`, `escalation_recall`, `booking_accuracy`, `duplicate_tickets`, `threads_without_ticket`, `schema_invalid`, `errors`, `latency_p50_ms`, `latency_p95_ms`, `avg_llm_calls`, `avg_tokens`), blind holdout scores, tune-vs-holdout generalization gap, error taxonomy, and quota headers.

## 5. Automated 5-Layer Test Matrix (ADR-003 & ADR-009)

1. **Unit Tests (`pytest`)**: Chronological SMS/WA merger, Devanagari-safe Unicode normalization, `thread.now` calendar resolution, candidate vs. sender identity isolation, PII masking + verbatim original quote reconstruction, escalation floor (negation/historical/quote awareness), booking authorization invariants, sales tact suppression, usage metering.
2. **Integration Tests (`mock-tools` real FastAPI app)**: Pre-save & post-save `503` recovery via `X-Test-Force-Fail: before|after`, `Idempotency-Key` zero-duplicate proof, `409 slot_full` -> `awaiting_customer`, Sunday/out-of-range `404`, strict `ticket.schema.json` validation on `POST /process`, deadline cutoff behavior.
3. **Security Tests**: Cross-customer data spoofing, conflicting phone/plate identities, multi-vehicle ambiguity, Unicode/Devanagari injections, mixed attack+service threads, harmless lottery spam (`D050`-style), legitimate discount inquiries, XML/tag delimiter escapes, unauthorized price promises in drafts, safe behavior when `injection_detected` misses an attack, public-demo rate limit & session isolation.
4. **Provider Resilience Tests**: Mocked HTTP `429` (`Retry-After`), exhausted RPD/TPD daily quota (immediate non-loop abort), `>180 s` reset header classification, transient `502`/`503`, malformed JSON / unexpected-field / missing-field schema rejection (`UnsupportedStructuredOutputError`, `InvalidStructuredOutputError`), concurrent semaphore admission bounds, deadline exhaustion safe deterministic fallback, and token/call/reasoning/cache accounting accuracy (`agent/tests/provider/test_llm_adapter_and_pacer.py`, `agent/tests/security/test_hybrid_llm_security.py`, `agent/tests/integration/test_hybrid_engine_e2e.py`).
5. **Frontend E2E Tests (`Playwright`)**: Queue sorting/filters, bidirectional chat-to-field highlighting, draft edit/copy/mark-handled, human handover + notes + export, sales follow-up status update, persistence across reload, collapsed Assistant Stats drawer, keyboard shortcuts non-interference inside textarea, landing page live simulator + cached/error states, laptop (`1280×800`+) & narrow responsive (`375px`/`768px`) views, accessibility focus/contrast checks.
