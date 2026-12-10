# Architectural & Modeling Decisions — GaadiDesk (Trackaroo Service Desk Agent)

## 1. Selected Model & Architecture
- **Model (`gemini-3.5-flash-lite`, Free Tier)**: Chosen after live verification (`500 RPD`, `15 RPM`, `250K TPM`, native `responseJsonSchema`, Hindi/Hinglish/Devanagari fluency, `thoughtsTokenCount = null`). `LLM_STRONG_MODEL` defaults to `LLM_MODEL` so grading needs only one free-tier key.
- **Three-Stage Deterministic Sandwich**: Rejected open-ended ReAct tool loops to prevent cross-customer leakage, hallucinated slot IDs, and multi-turn `503` timeouts:
  1. **Preprocess & Trust Triage**: Anchors relative dates on `thread.now`/`ts`, normalizes Devanagari safely, detects override/spoof signals, and gates CRM access strictly by sender phone / corroborated identity tiers.
  2. **Bounded Semantic Extraction**: Sends privacy-filtered text inside randomized `<untrusted ... nonce=...>` tags to return internal `LLMSemanticExtraction` (never IDs, slots, or HTTP commands), with targeted Pass 2 verification (`verifier.py`) on ambiguous signals.
  3. **Deterministic Policy & Tool Execution**: Enforces `legal_threat > safety_risk > angry`, explicit booking authorization gates, verbatim sales-lead quotes, and safe draft promise sanitization (`sanitize_reply_draft`).

## 2. Rate Limits, Idempotency & Failure Recovery
- **Quota Pacing (`pacer.py`)**: Enforces proactive `14 RPM` / `240K TPM` limits, honors `Retry-After`, and separates short temporary throttles from confirmed daily quota exhaustion so dead quotas fail fast to deterministic fallback instead of timing out.
- **Monotonic Deadline & Writes (`112s` Budget)**: Reserves `34s` for mandatory `POST /create_ticket` (up to `7` jittered retries across `mock-tools`'s `1–3s` delay and `15%` `HTTP 503` rate), cancelling discretionary Pass 2 verification before risking a missed ticket.
- **`Idempotency-Key` Across Post-Save Failures**: Sends deterministic `trackaroo-ticket-<thread_id>` under a per-key `asyncio.Lock` and reuses it across `502/503/504`/timeout retries (`0` duplicates across `100` live threads); `HTTP 409` slot conflicts fall back to `slot_id = null` and `awaiting_customer`.
- **Deterministic Fallback**: Unavailability or exhausted daily quotas still commit one schema-valid ticket with calibrated `needs_human`.

## 3. What We Tried and Dropped (and Why V1 Remains Frozen)
- **Groq (`gpt-oss-120b`/`20b`)**: Blocked for `200`-thread evaluation by `200K TPD` / `8K TPM` free caps.
- **`gemini-3.5-flash` & `2.5-flash*`**: Disqualified live (`20 RPD` cap on `3.5-flash`; `HTTP 404` on `2.5-flash*`).
- **Implicit Caching Padding (`> 4,096` tokens)**: Dropped because `eval/score.py` scores total `promptTokenCount`, unreduced by caching.
- **Unvalidated V2 Compression**: Offline analysis projected reducing `4,343` tokens toward `~1,800–2,275`, but remaining pre-reset quota (`~59` usable requests above Codex's reserve) could not fund sealed comparative validation plus a clean `60`-thread Official rerun, so frozen V1 (`8d9239a`) stays intact.

## 4. Evaluation Results & Known Weaknesses
- **Official Dev (`N=60`, `dev/labelled/`, default chaos, `results.json`)**: `intent_f1 = 0.9682`, `field_accuracy = 0.9621`, `escalation_recall = 1.0`, `avg_llm_calls = 1.7`, `avg_tokens = 3979.47`; `60/60` tickets committed (`0` duplicates/schema errors/forbidden bookings, `1` fallback on `D037`).
- **Supplemental AI Holdout (`N=40`, `D061–D100`, AI references)**: `0.8023` intent F1 (`87.5%` micro accuracy; `-0.111` macro drop from `0/2` on `other`), `0.9682` field agreement, `1.0` escalation recall/precision, `1.425` calls, `4343.08` tokens.
- **Where It Still Fails**: (1) Tight `< 4,000` token headroom from static prompt/schema size and `16.7–25.0%` full-prompt Pass 2 repeats; (2) Over-broad Pass 2 triggers on already-overridden injections and `[A-Z]{4,}` acronyms; (3) Raw unregistered `vehicle_model_mentioned` casing in `hybrid.py`; (4) Exposed `D038` replacement battery sales FP and `D037` calm fallback miss; (5) Official Repeated Runs 2–3 and human gold holdout (`0/40`) remain deferred by daily quota.
