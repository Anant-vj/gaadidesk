# Free-Tier Model Selection & Benchmarking Plan

> Implements [ADR-002](architecture-decisions.md). **No primary model is finalized yet.** All Blueprint quota claims are treated as unverified hypotheses until confirmed against live accounts and `dev_tune_40` benchmarks.

## 1. December 2026 Verified Provider Landscape (Pre-Benchmark Audit)

| Provider | Active Candidate Models (Verified Dec 2026) | Documented / Reported Free-Tier Constraints | Key Grading Risks to Verify Live |
|---|---|---|---|
| **Google Gemini API (AI Studio)** | `gemini-2.5-flash-lite`, `gemini-3.1-flash-lite` (also `gemini-3.1-flash-lite-preview`), `gemini-2.5-flash` | Google removed static global tables; exact RPM / input TPM / RPD are assigned dynamically per unbilled project in `aistudio.google.com/rate-limit`. Community baselines report ~10–15 RPM, ~250K TPM, ~500 RPD on Flash-Lite vs. tight RPD (e.g., 20–100 RPD) on standard/preview models. | **Must verify live RPD** on actual unbilled AI Studio project before choosing `3.1-flash-lite` vs `2.5-flash-lite`—any `< 250 RPD` cap fails 200 hidden threads! |
| **Groq Free Tier** | `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b` (`llama-3.3-70b-versatile` & `llama-3.1-8b-instant` retired Aug 16, 2026; `groq/compound` retired Sep 21, 2026) | `json_schema` strict structured output supported; `8,000 TPM`, `200,000 TPD`; cached tokens do not count against rate limits. **Critical warning**: Recent Groq updates show free accounts tightening from `30 RPM / 1,000 RPD` down to `10 RPM / 100 RPD` on some accounts. | **Two severe risks**: (a) `100 RPD` cap would kill a 200-thread eval; (b) `200K TPD` + `8K TPM` requires tight prompt/cache discipline even at higher RPD. Must verify on live Groq Console! |
| **OpenRouter (`:free`)** | `openrouter/free` / free community models | Unfunded accounts (`< $10` credits): **`50 RPD`**, `20 RPM`; `$10+` lifetime credits: `1,000 RPD`, `20 RPM` plus upstream capacity `429`s. | **Unviable as primary grading model** under Trackaroo's `₹0` assumption (`50 RPD` fails ~200 threads). Supported only via unified adapter. |
| **Ollama (Local)** | Local quantized models (e.g., Qwen/Gemma/GPT-OSS weights if pulled) | Hardware-bound (`ollama` is not currently installed on this workstation; grading containers run on Trackaroo infra). | Supported in adapter for local completeness; not targeted as primary Docker grading config unless explicitly required. |

## 2. Official Grading Env-Var Compatibility Rule

- Core engine must work end-to-end with **only** `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, `MOCK_TOOLS_URL`.
- Optional `LLM_STRONG_MODEL` is strictly intra-provider (same key/endpoint) and defaults silently to `LLM_MODEL` if unset.
- Recommended grading config in `DECISIONS.md` and `docker-compose.yml` must use one verified single-model winner that passes 200+ threads safely on standard free-tier grader keys.

## 2a. Milestone 3 Adapter, Schema & Caching Implementation

- **Unified Adapter (`agent/app/llm/adapter.py`)**: Asynchronous `httpx` client implementing structured extraction across `gemini` (`x-goog-api-key` header, `responseJsonSchema`, bounded `thinkingConfig`, `thoughtsTokenCount` + `cachedContentTokenCount`), `groq` (`json_schema` `strict: true`, `reasoning_effort`, `reasoning_format: "parsed"`), `openrouter` (`json_schema` `strict: true`), and `ollama` (`/api/chat` `format`, `trust_env=False`, `OLLAMA_HOST`). Unsupported strict-schema `400` responses raise `UnsupportedStructuredOutputError` with zero silent downgrade.
- **Strict Inlined Schema (`agent/app/llm/schema.py`)**: `build_inlined_strict_json_schema()` dereferences Pydantic v2 `$defs`/`$ref` nodes, enforces `additionalProperties: false`, and requires all properties on `LLMSemanticExtraction`.
- **Caching Realities**: Verified official docs indicate Gemini implicit caching requires `2,048` min tokens on 2.5 and `4,096` on 3.1/4, so the compact `<1,500`-token static system prefix stays below Gemini's automatic implicit caching floor (favoring Groq's prompt caching where supported unless prefix length changes).
- **Rate Pacing & Accounting (`agent/app/llm/pacer.py`, `agent/app/llm/interface.py`)**: Sliding-window RPM/TPM tracking, `asyncio.Semaphore` concurrency bound, `Retry-After` and Go-duration header parsing (`1m30s`, `450ms`), immediate `DailyQuotaExhaustedError` abort on daily limits or `>180 s` resets, and honest `LLMCallLedger` accounting (`tokens_estimated=True` whenever usage metadata is omitted on failed/unreported responses).
- **Reproducible Tuning Harness (`scripts/benchmark_tune.py`)**: Isolated runner restricted exclusively to `dev_tune_40` and `dev_labelled_sanity_20`; preserves blind holdout isolation and never writes root `results.json`.

## 3. Benchmarking Protocol on `dev_tune_40` (Phase 2 Gate)

Before locking the primary model, run controlled benchmarks exclusively on the `40` tuning threads (`dev_tune_40` in [dataset-partition.json](dataset-partition.json)) across viable candidates (at minimum: best live Gemini Flash/Flash-Lite candidate vs. best live Groq `gpt-oss` / `qwen3.8` candidate):

1. **Accuracy & Language Metrics**: `intent_f1` (macro), `field_accuracy`, `escalation_recall` & `escalation_precision`, `lead_recall` & `lead_precision`, Hinglish/Hindi accuracy subset, temporal/multi-turn resolution accuracy, prompt injection resistance.
2. **Reliability & Efficiency Metrics**: `schema_valid` rate (strict `json_schema` vs parse fallback), `avg_llm_calls`, `avg_tokens` (prompt + completion + reasoning/cache breakdown), `latency_p50_ms`, `latency_p95_ms`.
3. **200-Thread Feasibility Projection**: Extrapolate observed uncached tokens/call, RPM/TPM headers (`x-ratelimit-*`), and RPD/TPD usage against `200` sequential threads (`~220–260` calls) under `120 s` per-thread timeout.

## 4. Experimental Hypothesis: Optional Secondary Verification Policy

- **Experimental Hypothesis (Untested)**: Running a targeted second pass only when structural indicators appear—rather than arbitrary 20% caps or raw LLM confidence—will boost `escalation_recall` and `field_accuracy` with `< 0.3` extra average calls/thread.
- **Candidate Triggers to Test Experimentally**:
  1. Rule vs. LLM disagreement (e.g., deterministic escalation/injection heuristic flagged, LLM returned false).
  2. Multi-vehicle account where model selected ambiguous vehicle or missed `open_job` tie-breaker.
  3. Suspected Hinglish sarcasm / repeat-complaint frustration vs. anger boundary (`complaint` / `status_query` with `frustrated`).
  4. Invalid/non-verbatim `sales_lead.evidence` returned on Pass 1, or unresolved temporal conflict across multiple turns.

## 5. Current Blocker & Milestone 3 Status

- **Implemented & Offline-Verified**: All four provider adapters, strict schema inlining, `ProviderRatePacer`, Pass 1 + trigger-based Pass 2 `assess_verification_triggers()`, hybrid 5-tier precedence merge, grounded `compose_grounded_reply()`, `scripts/benchmark_tune.py`, and provider/security/E2E mocked tests are implemented and passing.
- **Pending Live Gate (Blocked on Credentials)**: No `LLM_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`, or `OPENROUTER_API_KEY` is configured in the workspace environment, and local `ollama` is unavailable. Therefore, live account RPM/TPM/RPD/TPD header inspection, `dev_tune_40` cross-model benchmarking, experimental Pass 2 verification uplift measurement, and final primary model selection remain **pending / blocked** until free-tier keys are supplied locally.
