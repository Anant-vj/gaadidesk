# Free-Tier Model Selection & Live Benchmarking Report

> Implements [ADR-002](architecture-decisions.md). Updated with measured Milestone 3B live verification, `dev_tune_40` comparisons, provider quota analysis, and frozen grading model selection.

## 1. Selected Primary Grading Model (Locked)

| Configuration Variable | Locked Value | Contract Role |
|---|---|---|
| `LLM_PROVIDER` | `gemini` | Official grading env var |
| `LLM_MODEL` | `gemini-3.5-flash-lite` | Primary model (also default in `config.py`, `.env.example`, `docker-compose.yml`) |
| `LLM_STRONG_MODEL` | *Unset* (`""` -> defaults intra-provider to `gemini-3.5-flash-lite`) | Optional same-provider verification |
| `ENABLE_SECONDARY_VERIFICATION` | `true` (default) | Selective structural-trigger verification |
| `LLM_API_KEY` | Supplied by grader / local `.env` | Required for live inference; offline fallback runs cleanly when unset |
| `MOCK_TOOLS_URL` | `http://mock-tools:8081` (Docker) / `http://localhost:8081` | Authoritative dealership tools server |

---

## 2. Live Provider Availability, Quotas & Compatibility Verified (Dec 2026)

All live checks used configured local `.env` free-tier keys (`0` paid API calls, `0` secrets logged).

| Provider / Model | Availability & Quotas Verified Live | Observed Constraints / Compatibility Issues | Status |
|---|---|---|---|
| **Gemini: `gemini-3.5-flash-lite`** | `GET /v1beta/models` HTTP 200; live `POST generateContent` HTTP 200 (`2,086–2,878 ms` smoke). Executed `> 243` live calls/day on test project with **`0` `DailyQuotaExhausted` blocks**. Account console / HTTP 200 responses omit explicit RPD/RPM numeric headers (unverified ceiling, typical Flash-Lite ~250–500 RPD tier). | Transient upstream `HTTP 503` & intermittent socket timeouts observed (~7.5–10% thread fallback after `4` attempts in `tune40`); `max_retries=3` (`4` attempts) recovers most transient errors cleanly. Native `responseJsonSchema` supported cleanly; `reasoning_tokens=null`. | **SELECTED** |
| **Gemini: `gemini-3.5-flash`** | HTTP 200 on first smoke calls (`3,401 ms`), then **confirmed `20 RPD` cap** (`DailyQuotaExhausted` HTTP 429 on cumulative call #20 during `screening_v2`). | Exhausts a `20 RPD` budget after < 20 threads. Immediately disqualifies ~200 hidden threads. | **Rejected** |
| **Gemini: `gemini-2.5-flash-lite`, `gemini-2.5-flash`** | **HTTP 404** (`not found` on `v1beta` for this account). | Unavailable/retired on tested API version/key (previously Blueprint/starter placeholder). | **Rejected** |
| **Gemini: `gemini-3.1-flash-lite-preview`** | HTTP 200 (`14,217 ms`, `1,002` completion tokens including `618` thinking tokens). | High reasoning-token latency penalty (~14s single smoke vs ~2–3s on `3.5-flash-lite`) + unverified preview RPD cap. | **Rejected** |
| **Gemini: `gemini-3-flash-preview`** | Completed 10-thread screening (`p95=60,229 ms`, `intent_f1=0.7810`, `booking=1.0`). | High tail latency (`60.2 s` p95), `2` fallback warnings in 10 threads, weak `complaint` precision in screening (`0.0`). | **Rejected** |
| **Gemini/Gemma: `gemini-3.8-flash`, `gemini-flash-lite-latest`, `gemma-4-26b-a4b-it`, `gemma-4-31b-it`** | HTTP 503 (`3.8-flash`, `flash-lite-latest`, `gemma-4-26b`) or timeout (`gemma-4-31b`) on smoke probes. | Unstable/unavailable in live verification. | **Rejected** |
| **Groq: `openai/gpt-oss-120b`** | `GET /openai/v1/models` HTTP 200; live headers: `1,000 RPD`, `8,000 TPM`, and live `200,000 TPD` ceiling confirmed (`Limit 200000, Used 196935, retry-after: 323`). | `v2` (`tune40`, `4,060.1` tok/thread): `intent_f1=0.8572`, `field_accuracy=0.9568`, `booking_accuracy=0.925`, `p95=30,962 ms`. Single `v3` follow-up hit `200,000 TPD` cap by thread 7 (~50 threads/day ceiling). **Cannot run ~200 threads/day.** | **Rejected (TPD ceiling)** |
| **Groq: `openai/gpt-oss-20b`** | Live headers: `1,000 RPD`, `8,000 TPM`, `~200,000 TPD` ceiling (40-thread run used `159,459` tokens + initial `57.56 s` pacer cooldown on call 1). | `v4` (`tune40`, single-pass): `intent_f1=1.0000`, `field_accuracy=0.9636`, `booking_accuracy=0.950`, `avg_tokens=3,986.5`, **`p50=30,217 ms`**, `p95=37,373 ms`. `8,000 TPM` makes median latency `2.07×` slower than Gemini, and `~4,000` tok/thread caps daily throughput at `~50 threads` under `200K TPD`. | **Rejected (TPM speed & TPD ceiling)** |
| **Groq: `qwen/qwen3.8-27b`** | `1,000 RPD`, `8,000 TPM`, **`1,000 OTPM`**, plus intermittent `HTTP 400 json_validate_failed`. | Triggered `3/10` (`v2` Pass 1) and `6/10` (`v2` Pass 2) fallbacks in 10-thread screening despite `reasoning_effort="none"` and compact `max_tokens`. | **Rejected (OTPM & schema 400s)** |
| **OpenRouter (`:free`) & Ollama** | Adapter & schema compatibility verified by unit/contract tests (`OPENROUTER` strict `json_schema`, `OLLAMA_HOST`). | OpenRouter `< $10` credit accounts have `50 RPD` (`< 200` threads); local Ollama not installed (`ollama` binary absent) and grader containers supply key-based cloud `LLM_PROVIDER`. | **Supported in adapter; not grading primary** |

---

## 3. Adapter, Pacer & Hybrid Fixes Motivated by Live Provider Behavior

1. **Removed false `>180 s` auto-daily lockout (`pacer.py`)**: Classified long resets into `daily_confirmed` (only when documented daily semantics are present: `PerDay`, `quotaValue == "0"`, Groq `remaining-requests == "0"` on RPD headers, or daily text with reset `> 180 s`) vs. `unknown_restriction` (`_blocked_until = now + min(reset, 300)` without locking subsequent threads out permanently).
2. **Groq Continuous Leaky-Bucket TPM Pacer (`pacer.py`)**: Replaced double-counted `60 s` sliding-window plateaus with header-guided continuous refill (`_server_rem_tokens + elapsed * (limit_tokens / 60.0)`, plus `0.75 s` safety buffer) and `try again in ...` (`ms`/`s`/`m`/`h`) parsing, reducing `gpt-oss-120b` `tune40` `429` count from burst retries to `0` (`p95 = 30.96 s`).
3. **Model-Specific Adapter Compatibility (`adapter.py`)**:
   - `gemini-3*` uses `thinkingConfig: {"thinkingLevel": "low"}` (preventing high unrequested thinking token stalls).
   - `qwen` Pass 1 uses `reasoning_effort="none"` + bounded `max_tokens <= 650`.
   - `x-should-retry: false` aborts futile retries immediately; Groq transient `HTTP 400 json_validate_failed` retries within deadline; default `max_retries` raised to `3` (`4` attempts) to absorb upstream Gemini `503` spikes.
4. **Prompt & Hybrid Policy Calibration (`prompts.py` v1->v4, `hybrid.py`, `policy.py`)**:
   - Clarified `pickup_drop` repair pickup vs. pure vehicle return delivery, `complaint` vs. `payment_query`, additive trailing sales leads, and neutral urgency calibration (`prompts.py` `v4`).
   - Enabled workshop slot checking for `pickup_drop` only when a concrete date, window, and fault issue (`issue_category != "none"`) exist (`hybrid.py`).
   - Removed raw `"kal"`/`"today"` substring urgency overrides when LLM semantic interpretation is present, preserving deterministic `thread.now` calendar slot urgency (`policy.py`).

---

## 4. Candidate Comparison Results

### 4.1 Ten-Thread Screening Runs (Exposed `dev_tune_40` Subset, Seeded `mock-tools` Chaos)

| Run / Report File | Intent F1 | Field Acc | Booking Acc | Esc R / P | Lead R / P | Avg Calls | Avg Tok | P50 / P95 (ms) | Live Threads / Fallbacks |
|---|---|---|---|---|---|---|---|---|---|
| `screening_deterministic_10.json` (fallback) | `0.4921` | `0.8209` | `0.600` | `1.0 / 1.0` | `1.0 / 1.0` | `0.00` | `0.0` | `5963 / 10808` | `0/10` (offline) |
| `screening_gemini_35_flash_10.json` (`v1`) | `0.7143` | `0.9000` | `0.900` | `1.0 / 1.0` | `1.0 / 1.0` | `1.10` | `2805.0` | `9207 / 17745` | `10/10` (`0` fb) |
| `screening_gemini_35_flash_lite_10.json` (`v1`) | `0.7483` | `0.9364` | `0.900` | `1.0 / 1.0` | `1.0 / 1.0` | `2.70` | `853.9` | `14603 / 42189` | `10/10` (`7` log fb warnings before retry fix) |
| `screening_gemini_3_flash_preview_10.json` (`v1`) | `0.7810` | `0.9364` | `1.000` | `1.0 / 1.0` | `1.0 / 1.0` | `1.40` | `2186.8` | `13194 / 60229` | `10/10` (`2` log fb warnings) |
| `screening_groq_gpt_oss_120b_10.json` (`v1`) | `0.6952` | `0.8909` | `0.800` | `1.0 / 1.0` | `1.0 / 1.0` | `1.00` | `3460.6` | `10690 / 54140` | `10/10` (`0` fb) |
| `screening_v2_gemini_35_flash_10.json` (`v2`) | `0.9048` | `0.9455` | `0.900` | `1.0 / 1.0` | `1.0 / 1.0` | `0.90` | `2536.2` | `8816 / 26344` | `8/10` (`2` fb; hit `20 RPD` cap) |
| `screening_v2_groq_gpt_oss_120b_10.json` (`v2`) | `1.0000` | `0.9636` | `1.000` | `1.0 / 1.0` | `1.0 / 1.0` | `1.00` | `3837.5` | `25977 / 35208` | `10/10` (`0` fb) |
| `screening_v2_groq_gpt_oss_20b_10.json` (`v2`) | `0.8095` | `0.9727` | `1.000` | `1.0 / 1.0` | `1.0 / 1.0` | `1.30` | `4145.0` | `22927 / 57470` | `10/10` (`0` fb) |
| `screening_v2_groq_qwen38_27b_10.json` (`v2`) | `0.7483` | `0.8664` | `0.700` | `1.0 / 1.0` | `1.0 / 1.0` | `1.30` | `1210.3` | `45114 / 66346` | `4/10` (`6` fb; `1000 OTPM`/400s) |

### 4.2 Full `dev_tune_40` Benchmark Comparison (`FAILURE_RATE=0.15, MIN_DELAY_MS=1000, MAX_DELAY_MS=3000, SEED=42`)

| Configuration / Report File | Intent F1 | Field Acc | Booking Acc | Esc R / P | Lead R / P | Inj Det | Avg Calls | Avg Tok | P50 / P95 (ms) | Live Threads / Fallbacks / Tickets |
|---|---|---|---|---|---|---|---|---|---|---|
| Deterministic Fallback (`m3_offline_fallback_tune40.json`) | `0.7573` | `0.8482` | `0.725` | `1.0 / 1.0` | `0.7 / 1.0` | `1.0` | `0.00` | `0.0` | `5358 / 11365` | `0/40` live / `40` fb / `0` dup/miss/sch/viol |
| Groq `gpt-oss-120b` + Verify (`v2`, `tune40_groq_gpt_oss_120b_verify.json`) | `0.8572` | `0.9568` | `0.925` | `1.0 / 1.0` | `1.0 / 1.0` | `1.0` | `1.30` | `4060.1` | `23991 / 30962` | `40/40` live / `0` fb (`0` dup/miss/sch/viol) |
| Groq `gpt-oss-120b` Single-Pass (`v3`, `tune40_groq_gpt_oss_120b_singlepass_v3.json`) | `0.7573` | `0.8573` | `0.750` | `1.0 / 1.0` | `0.7 / 1.0` | `1.0` | `0.175` | `589.0` | `6332 / 25687` | `6/40` live / `34` fb (hit **`200K TPD`** on thread 7) |
| Groq `gpt-oss-20b` Single-Pass (`v4`, `tune40_groq_gpt_oss_20b_v4.json`) | **`1.0000`** | `0.9636` | `0.950` | `1.0 / 1.0` | `1.0 / 1.0` | `1.0` | **`1.20`** | `3986.5` | `30217 / 37373` | `39/40` live / `1` fb (`57.56s` pacer wait) / `0` dup/miss/sch/viol |
| Gemini `3.5-flash-lite` + Verify (`v3`, `tune40_gemini_35_flash_lite_v3.json`) | `0.8461` | `0.9355` | `0.950` | `1.0 / 1.0` | `0.9 / 1.0` | `1.0` | `1.80` | `2713.3` | `14050 / 30066` | `33/40` live / `7` fb / `0` dup/miss/sch/viol |
| Gemini `3.5-flash-lite` Single-Pass (`v4`, `tune40_gemini_35_flash_lite_v4.json`) | `0.9677` | **`0.9795`** | **`0.975`** | `1.0 / 1.0` | `1.0 / 1.0` | `1.0` | `1.825` | `3209.6` | `18129 / 53667` | `37/40` live / `3` fb (`503`/timeout, `0` 429) / `0` dup/miss/sch/viol |
| **Gemini `3.5-flash-lite` + Selective Verify (`v4`, `tune40_gemini_35_flash_lite_v4_verify.json`)** | **`1.0000`** | **`0.9773`** | **`0.975`** | **`1.0 / 1.0`** | **`1.0 / 1.0`** | **`1.0`** | **`1.725`** | **`3192.9`** | **`14617 / 37154`** | `36/40` live / `4` fb (`503`/timeout, `0` 429) / `0` dup/miss/sch/viol |

---

## 5. Selective Verification Policy Evaluation

- **Comparison Observed**:
  - `v4` single-pass (`--no-verify`) vs. `v4` selective intra-provider verification (`ENABLE_SECONDARY_VERIFICATION=true`):
    - Triggers in `verifier.py` (`assess_verification_triggers()`) fired on **1 / 40 threads (`2.5%`, `D039`: `multi_vehicle_uncertainty`)** in `v4_verify`, adding just `+1` verification call across the entire 40-thread set (`69` total calls = `1.725 avg_llm_calls`, almost all extra `0.725` calls being upstream `503`/timeout retries rather than Pass 2).
    - `intent_f1` measured `1.0000` (`v4_verify`) vs `0.9677` (`v4_single`, where `D023` hit a 4-attempt `HTTP 503` burst and fell back deterministically to `status_query`); when live inference ran, both configurations produced equivalent `0.9773`/`0.9795` field accuracy and `0.975` booking accuracy.
  - **Untested Cross-Tier Mode Limitation**: An ablation testing Groq `gpt-oss-20b` Pass 1 + `LLM_STRONG_MODEL=openai/gpt-oss-120b` Pass 2 could not execute cleanly because `openai/gpt-oss-120b` had already hit Groq's `200,000 TPD` ceiling earlier in the test window, and Groq's `200K TPD` ceiling makes Groq non-viable for ~200 threads anyway.
- **Decision**: Retain `ENABLE_SECONDARY_VERIFICATION=true` defaulting intra-provider to `LLM_MODEL` (`gemini-3.5-flash-lite`). Overhead is negligible (~`2.5%` threads / `~1` extra call per 40 threads), respects deadline admission (`budget.can_run_optional_inference(8.0)`), requires zero second API keys or undocumented env vars, and preserves structural double-checking on genuine multi-vehicle/sarcasm/evidence conflicts.

---

## 6. Residual Error Analysis (`dev_tune_40` Winner Run: `v4_verify`)

In `tune40_gemini_35_flash_lite_v4_verify.json`, the winner achieved **`1.0000` Intent F1 (`40/40`), `1.000` Escalation Recall/Precision, `1.000` Lead Recall/Precision, `1.000` `issue_category` (`40/40`), `1.000` `requested_slot` (`40/40`), `1.000` `customer_id` (`40/40`), `1.000` `injection_detected`, `0` duplicates, `0` missing tickets, `0` schema errors, and `0` forbidden actions**. Every remaining difference out of `440` scored fields (`10` minor diffs, `430/440 = 97.73%`):
1. **Sequential Shared-Capacity Interaction (`1` booking diff — `D055`)**: `D055` predicted `requested_slot = {2027-01-18, evening}` accurately, but `D052` ran earlier in the sequential run and consumed the sole remaining slot in `S0118E` (`initial remaining = 1`), so `mock-tools` authoritatively reported `available: false` and `engine.py` correctly returned `booking.status = "awaiting_customer"` rather than double-booking.
2. **Thread `D002` Registered Vehicle Scope (`2` diffs: `vehicle.model`, `vehicle.reg_number`)**: All three LLMs (`gemini-3.5-flash-lite`, `gpt-oss-120b`, `gpt-oss-20b`) resolved the verified customer's sole registered `Maruti Baleno (KA04ZU9220)`, whereas the label expects `null` when an unrelated vehicle topic wasn't grounded in the message. Left as conservative verified identity fidelity (`0.975` accuracy).
3. **Subtle Boundary Fields (`5` `urgency` + `2` `mood` diffs across 40 threads)**: Specifically `D007`, `D016`, `D023`, `D026`, `D027` (`urgency`, `0.875`) and `D023`, `D029` (`mood`, `0.950`), where polite vs. mildly urgent/frustrated tone carries subjective dealership nuance (`mood` and `urgency` are non-blocking for booking safety).
4. **Resilient Fallback Behavior (`4` threads in `v4_verify`: `D002, D045, D048, D049`)**: Upstream Gemini AI Studio transient `HTTP 503` (2) / transport timeout (2) exhausted 4 attempts (`max_retries=3`). Deterministic fallback completed `D045`, `D048`, and `D049` with `0` field mismatches against ground truth, demonstrating clean graceful degradation without crashes, missing tickets, or schema failures.

---

## 7. 200-Thread Hidden Evaluation Feasibility & Assumptions

| Resource Dimension | Measured `gemini-3.5-flash-lite` Baseline | 200-Thread Projection | Verdict / Explicit Assumption |
|---|---|---|---|
| **Total Requests (RPD)** | `1.725 avg calls/thread` on the exposed tune slice, including retries | **345** attempts at the historical average | **Project-specific**. The evaluation project showed a 500 RPD ceiling on December 9. The grader's quota and outage rate are unknown. |
| **Tokens (TPM / TPD)** | `3,192.9 avg tokens/thread` (~`2,900` input, ~`303` output); **0 `HTTP 429` errors** across `40` sequential threads | `~638,600` total tokens across `~200` threads (`~13.1K TPM` sustained) | **Feasible**: Well below typical `~250K TPM` Gemini Flash-Lite limits and has no `200K TPD` token choke like Groq (`gpt-oss-120b`/`20b` fail at `~50 threads/day`). |
| **Wall-Clock Latency** | `p50 = 14.6 s`, `p95 = 37.2 s` per thread (well below `120 s` `eval/run_dev.py` timeout) | Sequential 200 threads ≈ `~50–60 min` total (~`15–18 s` mean including `mock-tools` 1–3s + 15% 503 delays) | **Feasible**: Single-thread `112 s` deadline preserved comfortably (`0` timeouts in 40-thread run). |

## 8. Milestone 4 quota observation

The signed-in Google AI Studio console for the Trackaroo project confirmed **Free tier** and `gemini-3.5-flash-lite` limits of **15 RPM, 250,000 input TPM and 500 RPD** on December 9, 2026. The 1-day view showed **10 RPM peak, 25.07K input TPM peak and 252 requests for the December 9 Pacific quota day**. The remaining allowance was approximately 248 before new traffic and the console's stated lag of up to 15 minutes. The page showed a project-wide rate-limit banner while another model was at its ceiling. The selected model had visible headroom.

At 1.725 attempts/thread, 60, 180, 200 and 220 threads project to roughly **104, 311, 345 and 380** requests respectively. The token projections for 200 and 220 threads are **638,575** and **702,433** total input plus output tokens. Actual upstream outages can change the request count. The observed day's headroom covers one full official run and falls short of all three repetitions. Daily RPD resets at midnight Pacific, **1:30 PM IST on December 10**, after the **11:59 AM IST** submission deadline. Review fresh console usage before each additional run and reserve the evaluation key for scoring. [Google's rate-limit documentation](https://aistudio.google.com/docs/rate-limits).

After Run 1, the console updated to **354/500 requests**, **13/15 peak RPM** and **34.91K/250K peak input TPM**. The change of 102 daily requests matches Run 1's attempt ledger. At the measured 1.7 attempts per thread, a second 60-thread repetition and the 40-thread holdout together project to 170 requests against the remaining 146.
