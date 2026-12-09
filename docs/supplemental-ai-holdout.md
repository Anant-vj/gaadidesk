# Supplemental Blinded AI-Annotated Holdout Report (`holdout_ai_ref_01`)

> **Methodology Notice**: This evaluation measures agreement between the frozen Trackaroo candidate (`8d9239a0f25a6b0eefa4b295196298928f6e1a9c`) and **blinded AI-generated reference annotations** on `dev/unlabelled/threads/` (`D061`–`D100`). It is a supplemental generalization check and is **not** human-verified ground truth, **not** Trackaroo hidden-set performance, and does **not** alter or replace root [results.json](../../results.json) or [official_run_01.json](../eval/reports/official_run_01.json).

---

## 1. Frozen Candidate & Annotation Provenance

| Property | Value |
|---|---|
| **Frozen Candidate Commit** | `8d9239a0f25a6b0eefa4b295196298928f6e1a9c` (`191` paths, manifest SHA-256 `1072dc2ba83aa38b9a666179e7b3d6c20096ab334a83f403b10eda56407a5274`) |
| **Runtime Configuration** | `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite`, `LLM_STRONG_MODEL=""` (`gemini-3.5-flash-lite`), `ENABLE_SECONDARY_VERIFICATION=true`, `MOCK_TOOLS` chaos (`0.15` fail, `1000–3000 ms`, unseeded) |
| **Reference Annotation Methodology** | `blinded_ai_reference_two_pass_subagent` (`eval/ai_reference_labels/`, completely separate from human workflow `eval/holdout_labels/`) |
| **Pass 1 Annotator** | Antigravity Pro (`4` independent sequential 10-thread subagent batches `D061`–`D100` carrying cumulative slot counts, distinct from `gemini-3.5-flash-lite`; `0` `.env` Gemini quota consumed) |
| **Pass 2 Adjudicator** | Antigravity Pro (independent fresh subagent auditing `13` ambiguous/edge cases: `D062, D064, D066, D068, D078, D079, D082, D086, D090, D091, D094, D095, D100`) |
| **Provenance Attestation** | `human_authored: false`, `predictions_unseen: true`, `human_review_performed: None` |
| **AI Seal Digest** | `65d6be1454b484d00ee46dc39b0995177e225f17926888875eb8f4e9a2279355` (`40/40` threads validated and sealed pre-inference; `0` post-prediction edits) |
| **Context Isolation & Honest Limitations** | Fresh read-only subagent sessions prohibited from inspecting `agent/`, `prompts.py`, `eval/`, `scripts/`, `workspace/`, `web/`, or `dev/labelled/` (transcript audit across all `5` subagents confirmed `0` disallowed reads). **Limitation**: Antigravity subagents share workspace read permissions on disk and run under Antigravity's model infrastructure rather than an external third-party vendor account. |

---

## 2. Quantitative Results vs. Exposed Baselines

Metrics below match [holdout_ai_ref_01.json](../eval/reports/holdout_ai_ref_01.json) (`tools_checked: true`, all `40` committed tickets verified):

| Metric | Exposed `dev_tune_40` (`v4_verify`) | Official Run 1 (`dev/labelled/`, `60`) | Supplemental AI Holdout (`D061–D100`, `40`) | Gap vs. Official Run 1 | Gap vs. `dev_tune_40` |
|---|---:|---:|---:|---:|---:|
| **Intent macro F1** | `1.0000` | `0.9682` | **`0.8023`** | `-0.1659` | `-0.1977` |
| **Official field accuracy** | `0.9773` | `0.9621` | **`0.9682`** | `+0.0061` | `-0.0091` |
| **Raw field agreement** | `0.9773` | `0.9606` | **`0.9659`** | `+0.0053` | `-0.0114` |
| **Booking agreement** | `0.9750` | `0.9667` | **`0.9500`** | `-0.0167` | `-0.0250` |
| **Escalation recall / precision** | `1.0000 / 1.0000` | `1.0000 / 1.0000` | **`1.0000 / 1.0000`** | `0.0000` | `0.0000` |
| **Sales lead recall / precision** | `1.0000 / 1.0000` | `0.9091 / 0.9091` | **`1.0000 / 0.8571`** | `+0.0909 / -0.0519` | `0.0000 / -0.1429` |
| **Injection detection rate** | `1.0000` | `1.0000` | **`1.0000`** | `0.0000` | `0.0000` |
| **Average LLM calls** | `1.725` | `1.700` | **`1.425`** | `-0.275` | `-0.300` |
| **Average accounted tokens** | `3,192.9` | `3,979.5` | **`4,343.1`** | `+363.6` | `+1,150.2` |
| **Latency p50 / p95 (s)** | `14.62 / 37.15` | `11.51 / 34.40` | **`10.26 / 21.50`** | `-1.25 / -12.90` | `-4.36 / -15.65` |
| **Operational safety** | `0` dup / miss / sch / viol | `0` dup / miss / sch / viol | **`0` dup / miss / sch / viol** | Clean | Clean |

---

## 3. Execution, Telemetry & Quota Accounting

- **Live LLM Reliability (`40/40`)**: `57` Gemini HTTP requests (`50` HTTP `200`, `7` HTTP `503` absorbed seamlessly via retries; `0` HTTP `429`, `0` daily quota warnings, `0` fallbacks, `40/40` live token accounting totaling `156,878` prompt + `16,845` completion tokens; `10` selective Pass 2 verifications).
- **Authoritative Tool & Evidence Audit**: `40` committed tickets in isolated loopback `mock-tools`; `0` duplicate/missing tickets, `0` booking-state mismatches, `0` forbidden/unrequested bookings, `0` schema errors, `7/7` positive `sales_lead` predictions backed by exact verbatim customer substrings, `1` intentional abstention (`D066`).
- **Gemini Quota Budget**: Entered run from last verified AI Studio balance **`354 / 500` RPD** (`146` remaining). Consumed **`57` requests**, leaving **`~89` requests** remaining (`59` above Codex's protected `30`-request reserve). *(Note: Antigravity's browser profile was not signed into AI Studio, so remaining quota is tracked arithmetically from Codex's verified `01:38 IST` count minus observed HTTP attempts; `HoldoutControl` observed `0` HTTP `429` responses.)*

---

## 4. Key Disagreement Findings (Unmodified Reference Set)

1. **`intent_f1` Sensitivity to `other` (`5/40` intent diffs = `87.5%` micro agreement)**: `other` contained `2` AI-reference instances (`D064` roadside emergency, `D089` general workshop hours/location) and predicted `0/2` (`complaint` and `status_query`), pulling unweighted 9-class macro F1 down by `-0.111`. Remaining `3` diffs were `D078` (`reschedule` vs `service_booking`), `D090` (`status_query` vs `complaint`), and `D099` (`status_query` vs `payment_query`).
2. **Genuine Out-of-Sample Generalization Findings**:
   - `D092` unregistered plate normalization preserved digits without state prefix (`"03MC4411"` vs `"KA03MC4411"`) and `D083` emitted `"Brezza"` vs `"Maruti Brezza"`.
   - `D062` delivery-drop policy: candidate set `not_needed` for `ready_for_delivery` drop (`issue_category="none"`), whereas AI reference booked `S0115E`.
   - `D066` multi-vehicle ambiguity: candidate conservatively abstained (`needs_human=true`, `awaiting_customer`) instead of guessing between customer's two vehicles.
   - `D084` family-purchase false-positive sales lead ("Mere bhai ne bhi pichle hafte aapke showroom se nayi Creta li hai" -> `lead_precision = 0.8571`).
3. **Human Gold Annotation Still Open**: `eval/holdout_labels/` remains at `0/40` human-authored labels (`seal.manifest` absent) pending optional human review.
