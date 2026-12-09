# V2 Token Budget Analysis (Read-Only Audit)

> **Scope & Provenance**: Zero-inference offline audit of frozen candidate `8d9239a0f25a6b0eefa4b295196298928f6e1a9c` (`gemini-3.5-flash-lite`, Prompt `v4`) across `dev_tune_40` ([tune40_gemini_35_flash_lite_v4_verify.json](../eval/reports/tune40_gemini_35_flash_lite_v4_verify.json)), Official Run 1 ([official_run_01.json](../eval/reports/official_run_01.json)), and Supplemental AI Holdout ([holdout_ai_ref_01.json](../eval/reports/holdout_ai_ref_01.json)). Every number explicitly distinguishes **directly measured provider usage**, **exact offline request reconstruction**, **empirical linear regression** ($R^2 = 0.9850$), and **estimated bounds**.

---

## 1. Executive Explanation of the Token Progression

| Dataset / Run | Threads | Total HTTP Attempts | Avg Calls / Thread | Billed `200` Responses | Fallback Threads (`0` acct tok) | Pass 2 Verifications (%) | Avg Accounted Tokens / Thread | Tokens / Live `200` Call |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **1. `dev_tune_40` (`v4_verify`)** | `40` | `69` | `1.725` | `37` (`0.925`/thread) | `4` (`10.0%`, `0` acct; server cost unknown) | `1 / 40` (`2.5%`) | **`3,192.88`** | `~3,451.8` |
| **2. Official Run 1 (`dev/labelled/`)** | `60` | `102` | `1.700` | `69` (`1.150`/thread) | `1` (`1.7%`, `0` acct; server cost unknown) | `10 / 60` (`16.7%`) | **`3,979.47`** | `~3,460.4` |
| **3. Supplemental AI Holdout (`D061–D100`)** | `40` | `57` | `1.425` | `50` (`1.250`/thread) | `0` (`0.0%`; `7` retried `503`s = `0` acct) | `10 / 40` (`25.0%`) | **`4,343.08`** | `~3,474.5` |

### Why Tokens Increased While `avg_llm_calls` Decreased

Reconstructing all `140` threads (`dev_tune_40`, `official_60`, `holdout_40`) proves **threads did NOT get longer**:
- Mean customer+dealer message body length is virtually identical across datasets (`264.5` chars on `official_60` vs `267.0` chars on `holdout_40`), and full reconstructed `user_prompt` length is slightly *smaller* on `holdout_40` (`1,804.5` chars vs `1,820.1` on `tune40` and `1,820.8` on `official_60`).
- Measured single-pass calls cost identically on Official vs. Holdout (`3,476.4` vs `3,445.7` accounted tokens).

Instead, **three mechanical factors** created the `3,192.9 -> 3,979.5 -> 4,343.1` progression:
1. **Unaccounted Failed Requests (`tune40` Accounting Artifact)**: `adapter.py` increments `ledger.llm_calls += 1` before every HTTP attempt, but only adds `prompt_tokens` / `completion_tokens` in `ledger.record_success(resp)` on HTTP `200`. On `tune40`, `32` upstream `503`/timeout failures left `4` fallback threads at `0` accounted tokens (so accounted billed responses averaged `0.925`/thread -> `3,192.9` accounted tokens/thread). On Holdout, `0` threads fell back and `7` `503` failures occurred (`1.425` attempts, `1.250` accounted `200`s/thread). **Crucial distinction**: `0` accounted tokens in `UsageInfo` only measures non-`200` ledger exclusion, **not** proven zero server-side processing by the provider for timed-out or aborted requests.
2. **Pass 2 Verification Frequency Surge (`2.5% -> 16.7% -> 25.0%`)**: Prompt `v4` was calibrated on `tune40`, where Pass 2 triggered once (`2.5%`). Out-of-sample, Pass 2 jumped to `10/60` (`16.7%`, adding `+561.00` incremental tokens/thread across all 60 Official threads) and `10/40` (`25.0%`, adding **`+897.38` incremental tokens/thread** across all 40 Holdout threads) because Pass 2 resends the entire static prefix, JSON schema, and full user prompt (`~7,035.2` total per verified thread vs `~3,445.7` single-pass).
3. **Zero Implicit Caching Benefit**: Across all `79` measured single-pass Gemini calls, max `promptTokenCount` was `3,701` (Official) / `3,364` (Holdout) — below Gemini 3.x/4's `4,096`-token implicit cache minimum (`cachedContentTokenCount = 0`). Furthermore, Gemini `promptTokenCount` (scored by `eval/score.py`) includes cached tokens regardless.

---

## 2. Reconciled Additive Accounting (`1x` Base Pass + Incremental Pass 2)

To prevent double-counting, total per-thread accounted consumption is decomposed strictly additively as **one Base Pass (`1x`) + Incremental Pass 2 overhead**:

| Run / Dataset | `1x` Base Pass (In + Out = Total) | Incremental Pass 2 Overhead (`+In + +Out = +Total`) | Exact Measured Total / Thread |
|---|---:|---:|---:|
| **Official Run 1 (`N = 60`, `59` live, `10` Pass 2)** | `3,089.83 + 328.63` = **`3,418.47`** *(incl. `1` `0`-acct fallback)* | `+510.52 + +50.48` = **`+561.00`** (`16.7%` Pass 2 rate) | **`3,979.47`** (`3,600.35 + 379.12`) |
| **Supplemental AI Holdout (`N = 40`, `40` live, `10` Pass 2)** | `3,117.03 + 328.67` = **`3,445.70`** | `+804.92 + +92.46` = **`+897.38`** (`25.0%` Pass 2 rate) | **`4,343.08`** (`3,921.95 + 421.13`) |

### Component Breakdown Inside the `1x` Base Pass + Incremental Pass 2 (`holdout_ai_ref_01`)

Linear regression across all `N = 79` measured single-pass Gemini `200` responses (`49` Official + `30` Holdout) yields:
$$\text{prompt\_tokens} = 2{,}361.7 + 0.4213 \times \text{len}(\text{user\_prompt}) \quad (R^2 = 0.9850)$$

Applying the empirical slope (`0.4213` tok/char; static prefix prose vs JSON schema allocated proportionally from exact reconstructed char counts since Gemini `promptTokenCount` is unitemized) yields a **non-overlapping** `holdout_40` (`1x` Base + Incremental Pass 2) breakdown:

| Component | Method / Provenance | Measured Size (`holdout_40` mean) | V1 Per-Call (`1x` Base Tok) | Share of Total (`4,343.08`) | Est. Unvalidated V2 Change *(on `1x` Base ONLY)* | Risk / Caveat |
|---|---|---:|---:|---:|---|---|
| **1. `SYSTEM_PROMPT` (`v4`)** | Reconstructed + regression intercept | `6,951` chars | `~1,381` | `31.8%` | `-680 to -800` tok/thread | Medium (keep intent/escalation rules crisp) |
| **2. `FEW_SHOT_EXAMPLES` (A–E)** | Reconstructed + regression intercept | `1,819` chars | `~361` | `8.3%` | `-160 to -190` tok/thread | Low-Medium |
| **3. `responseJsonSchema` (`23` props)** | Reconstructed (`3,117` JSON chars) + intercept | `3,117` chars (`321` desc + `2,796` spec) | `~620` | `14.3%` | `-170 to -240` tok/thread | Low (`superseded_dates` -> ID list; drop descriptions) |
| **4. `CALENDAR` (26 days)** | Exact chars × `0.4213` slope | `512.4` chars | `~216` | `5.0%` | `-110 to -160` tok/thread | Low (keep ISO validator; watch multi-day turns) |
| **5. `AUTHORIZED_CRM_CONTEXT`** | Exact chars × `0.4213` slope | `357.9` chars | `~151` | `3.5%` | `-65 to -95` tok/thread | Very Low (keep CRM isolation intact) |
| **6. `DETERMINISTIC_CANDIDATE_HINTS`** | Exact chars × `0.4213` slope | `242.6` chars | `~102` | `2.3%` | `-40 to -60` tok/thread | Very Low |
| **7. Message Headers, Tags & Section Framing** | Exact chars (`210.3` hdr + `214.3` boilerplate) × `0.4213` | `~425` chars | `~179` | `4.1%` | `-60 to -90` tok/thread | Very Low (preserve `<untrusted nonce=...>` tags) |
| **8. Conversation Text (Actual Messages)** | Exact chars (`267.0` mean; `6/40` Devanagari) × `0.4213` | `267.0` chars | `~112` | `2.6%` | **`0` (Preserve 100%)** | High if altered (keep completely intact) |
| **Regression residual** | `3,117.03` meas. in vs `3,122.0` sum (`1-R²`) | — | `-5` | `-0.1%` | — | — |
| **9. Base Pass Completion Output (`1x`)** | Directly measured Gemini `candidatesTokenCount` | `328.67` tok | `328.7` | `7.6%` | `-90 to -130` tok/thread | Low |
| **SUBTOTAL: `1x` Base Pass** | **Exact Holdout single-call baseline (`1.0x`)** | **`14,445` body chars/call** | **`3,445.70`** | **`79.3%`** | **`-1,375 to -1,765` -> `~1,680–2,070` V2 Base** | *No Pass 2 overlap* |
| **10. Incremental Pass 2 Verification** | Exact measured (`10/40 = 25%` × `+3,589.5` tok/verified thread) | `10` verified threads (`+3,219.7` in, `+369.8` out each) | *(+3,590 when triggered)* **`+897.38`** | **`20.7%`** | Computed **only** on compressed V2 Pass 2 (`5–10%` × `~500–2,050` = `+25 to +205` tok/thread) -> **`-692 to -872` vs V1 `+897.38`** | Pruning triggers must be regression-tested for co-occurring field edits |
| **11. Reasoning (`thoughtsTokenCount`)** | Directly measured in smoke tests (`gemini-3.5-flash-lite`) | `null` | `0` | `0.0%` | `0` | None |
| **12. Failed `HTTP 503` / Timeout Attempts** | Observed (`7` Holdout, `33` Official, `32` Tune40) | `0` accounted tok (`record_success` only) | `0` acct *(server-side unknown)* | `0.0%` acct | `0` accounted *(adds latency)* | Failed requests are unknown server usage, NOT proven zero |
| **RECONCILED TOTAL (`holdout_ai_ref_01`)** | **Exact sum (`156,878` in + `16,845` out) / `40`** | — | **`4,343.08` (meas.)** | **`100.0%`** | **Unvalidated Est. V2: `~1,800–2,275` tok/thread** | **Strictly additive; zero double-counting** |

> **Key Finding (Non-Overlapping)**: Only **`2.6%` (`~112` tokens/thread on Base Pass, or `~3.2%` across `1.25` billed calls)** of holdout spend is actual customer-dealer conversation text; **`54.4%` on `1x` Base Pass (`68.0%` across `1.25` calls)** is static prompt/schema boilerplate, and **`20.7%` (`+897.38` tok/thread)** is incremental Pass 2 repetition.

---

## 3. Caching & 200-Thread Unvalidated Projection

- **Implicit Caching Reality**: Google Gemini API serializes `responseJsonSchema` near the top of the prompt prefix and requires `>= 2,048–4,096` tokens (`4,096` on Gemini 3.x/4) for `cachedContentTokenCount > 0`. Even if static tokens were artificially inflated above `4,096` to chase caching, `eval/score.py` evaluates `usage.prompt_tokens + usage.completion_tokens` using total `promptTokenCount`, which **does not shrink** when tokens are cached. Therefore, **raw prompt, schema, context, and verification shrinkage** is the only lever that reduces Trackaroo's scored token metric (`avg_tokens`) **and** decreases latency/TPM pressure across `200` hidden threads.
- **200-Thread Projection Comparison**:
  - **V1 Measured Baseline** (extrapolated linearly from Holdout `4,343.08` tok/thread; Official Run 1 was `3,979.47`): **`~868,615` accounted tokens** across `200` threads (exceeds `4,000` avg target if holdout `25%` verification rate recurs) and `~285–345` RPD (`1.425–1.725` attempts/thread).
  - **Unvalidated Theoretical V2 Estimate** (projected **`~1,800–2,275` tok/thread** = `~1,680–2,070` `1x` Base + `~25–205` non-overlapping Pass 2 overhead at `1.05–1.10` billed calls/thread): **`~360,000–455,000` tokens** across `200` threads (`~210–245` RPD). This remains strictly an **unvalidated analytical projection** until executed live against fresh sealed validation and full `60`-thread Official benchmarks.
