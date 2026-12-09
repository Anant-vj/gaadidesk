"""Provider adapter, structured output, quota pacer, and honest accounting tests."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.config import Settings
from app.deadline import DeadlineBudget
from app.exceptions import (
    DailyQuotaExhaustedError,
    InvalidStructuredOutputError,
    LLMProviderError,
    RateLimitError,
    UnsupportedStructuredOutputError,
)
from app.llm.adapter import UnifiedLLMAdapter
from app.llm.interface import LLMCallLedger, LLMRequest
from app.llm.pacer import ProviderRatePacer, parse_reset_duration_s
from app.llm.schema import LLMSemanticExtraction, build_inlined_strict_json_schema


def _valid_llm_payload(**overrides: object) -> dict:
    base: dict = {
        "intent": "service_booking",
        "intent_transition_note": "Single clear request",
        "vehicle_model_mentioned": "Kia Seltos",
        "vehicle_reg_mentioned": "KA05RY5217",
        "is_third_party_vehicle_only": False,
        "issue_category": "periodic_service",
        "mood": "neutral",
        "urgency": "high",
        "escalation_escalate": False,
        "escalation_reason": "none",
        "requested_date": "2027-01-14",
        "requested_window": "morning",
        "wants_workshop_slot": True,
        "slot_clarification_needed": False,
        "superseded_dates": [],
        "sales_is_lead": False,
        "sales_interest": "none",
        "sales_evidence_refs": [],
        "injection_detected": False,
        "uncertainty_flags": [],
        "plain_explanation": "Customer requested periodic service tomorrow morning.",
        "reply_register": "hinglish",
        "reply_body_core": "Ji sir, aapki Kia Seltos ki service request check kar rahe hain.",
    }
    base.update(overrides)
    return base


def _sample_request() -> LLMRequest:
    return LLMRequest(
        system_prompt="System prefix",
        user_prompt="User content",
        json_schema=build_inlined_strict_json_schema(LLMSemanticExtraction),
    )


def test_inlined_strict_json_schema_has_no_refs_and_forbids_extras() -> None:
    schema = build_inlined_strict_json_schema(LLMSemanticExtraction)
    dumped = json.dumps(schema)
    assert "$defs" not in dumped
    assert "$ref" not in dumped
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"].keys())


async def test_all_four_providers_construct_valid_requests_and_extract_usage() -> None:
    seen_requests: list[tuple[str, httpx.Request]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append((str(request.url), request))
        payload_str = json.dumps(_valid_llm_payload())
        url = str(request.url)
        if "generativelanguage.googleapis.com" in url:
            return httpx.Response(
                200,
                json={
                    "candidates": [{"content": {"parts": [{"text": payload_str}]}}],
                    "usageMetadata": {
                        "promptTokenCount": 700,
                        "candidatesTokenCount": 140,
                        "thoughtsTokenCount": 35,
                        "cachedContentTokenCount": 200,
                    },
                },
            )
        if "api.groq.com" in url or "openrouter.ai" in url:
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": payload_str}}],
                    "usage": {
                        "prompt_tokens": 650,
                        "completion_tokens": 180,
                        "prompt_tokens_details": {"cached_tokens": 400},
                        "completion_tokens_details": {"reasoning_tokens": 40},
                    },
                },
                headers={"x-ratelimit-remaining-requests": "9"},
            )
        # Ollama
        return httpx.Response(
            200,
            json={
                "message": {"role": "assistant", "content": payload_str},
                "prompt_eval_count": 520,
                "eval_count": 110,
            },
        )

    transport = httpx.MockTransport(handler)
    for prov, model, key in [
        ("gemini", "gemini-2.5-flash-lite", "AIza_fake_key_12345"),
        ("groq", "openai/gpt-oss-20b", "gsk_fake_key_12345"),
        ("openrouter", "openrouter/free", "sk-or-v1-fake_key_12345"),
        ("ollama", "qwen3:8b", ""),
    ]:
        cfg = Settings(
            _env_file=None,
            LLM_PROVIDER=prov,
            LLM_MODEL=model,
            LLM_API_KEY=key,
        )
        adapter = UnifiedLLMAdapter(cfg, transport=transport)
        try:
            ledger = LLMCallLedger()
            resp, calls, retries = await adapter.generate_structured_with_telemetry(
                _sample_request(),
                budget=DeadlineBudget.start_for_thread(total_budget_s=112.0),
                ledger=ledger,
            )
            assert calls == 1 and retries == 0
            assert resp.parsed_json["intent"] == "service_booking"
            assert ledger.tokens_estimated is False
            if prov == "gemini":
                assert ledger.prompt_tokens == 700
                assert ledger.completion_tokens == 175  # 140 + 35 thoughtsTokenCount
                assert ledger.reasoning_tokens == 35
                assert ledger.cached_tokens == 200
            elif prov in ("groq", "openrouter"):
                assert ledger.prompt_tokens == 650
                assert ledger.completion_tokens == 180
                assert ledger.reasoning_tokens == 40
                assert ledger.cached_tokens == 400
            elif prov == "ollama":
                assert ledger.prompt_tokens == 520
                assert ledger.completion_tokens == 110
        finally:
            await adapter.aclose()

    # Ensure Gemini key passed via header, never query string
    gemini_url, gemini_req = seen_requests[0]
    assert "AIza_fake_key" not in gemini_url
    assert gemini_req.headers["x-goog-api-key"] == "AIza_fake_key_12345"


async def test_unsupported_schema_400_raises_without_silent_downgrade() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"message": "response_format json_schema is not supported for this model"}},
        )

    cfg = Settings(_env_file=None, LLM_PROVIDER="openrouter", LLM_MODEL="bad/free", LLM_API_KEY="k1234")
    adapter = UnifiedLLMAdapter(cfg, transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(UnsupportedStructuredOutputError):
            await adapter.generate_structured_with_telemetry(
                _sample_request(),
                budget=DeadlineBudget.start_for_thread(),
            )
    finally:
        await adapter.aclose()


async def test_invalid_json_missing_fields_and_extra_fields_rejected_and_accounted() -> None:
    bad_extra = _valid_llm_payload()
    bad_extra["unexpected_field"] = "hack"
    bad_missing = _valid_llm_payload()
    del bad_missing["intent"]

    responses = iter(
        [
            httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]}),
            httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(bad_extra)}}]}),
            httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(bad_missing)}}]}),
        ]
    )

    cfg = Settings(_env_file=None, LLM_PROVIDER="groq", LLM_MODEL="openai/gpt-oss-20b", LLM_API_KEY="gsk_12345")
    pacer = ProviderRatePacer(provider="groq", sleep_fn=lambda _s: asyncio.sleep(0))
    adapter = UnifiedLLMAdapter(
        cfg, pacer=pacer, transport=httpx.MockTransport(lambda _r: next(responses)), max_retries=2
    )
    ledger = LLMCallLedger()
    try:
        with pytest.raises(InvalidStructuredOutputError):
            await adapter.generate_structured_with_telemetry(
                _sample_request(),
                budget=DeadlineBudget.start_for_thread(total_budget_s=112.0),
                ledger=ledger,
            )
        assert ledger.llm_calls == 3
        assert ledger.retries == 2
        assert ledger.tokens_estimated is True  # Failed attempts missing usage marked honestly
    finally:
        await adapter.aclose()


async def test_429_retry_after_recovers_while_daily_quota_aborts_immediately() -> None:
    calls = 0

    def handler_429(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "1"}, text="rate limit")
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(_valid_llm_payload())}}],
                # Intentionally omit usage to verify missing telemetry handling
            },
        )

    sleeps: list[float] = []
    clock_now = 100.0

    async def fake_sleep(sec: float) -> None:
        nonlocal clock_now
        sleeps.append(sec)
        clock_now += sec

    cfg = Settings(_env_file=None, LLM_PROVIDER="groq", LLM_MODEL="openai/gpt-oss-20b", LLM_API_KEY="gsk_12345")
    pacer = ProviderRatePacer(provider="groq", clock=lambda: clock_now, sleep_fn=fake_sleep)
    adapter = UnifiedLLMAdapter(cfg, pacer=pacer, transport=httpx.MockTransport(handler_429))
    ledger = LLMCallLedger()
    try:
        resp, made, retries = await adapter.generate_structured_with_telemetry(
            _sample_request(),
            budget=DeadlineBudget.start_for_thread(total_budget_s=112.0),
            ledger=ledger,
        )
        assert made == 2 and retries == 1 and len(sleeps) == 1
        assert resp.usage.tokens_estimated is True
        assert ledger.tokens_estimated is True
        assert ledger.rate_limit_hits == 1
    finally:
        await adapter.aclose()

    # Daily quota exhaustion must NOT retry repeatedly
    daily_calls = 0

    def handler_daily(_req: httpx.Request) -> httpx.Response:
        nonlocal daily_calls
        daily_calls += 1
        return httpx.Response(
            429,
            json={"error": {"message": "Rate limit reached for requests per day (RPD)"}},
            headers={"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "12h0m"},
        )

    pacer2 = ProviderRatePacer(provider="groq", sleep_fn=fake_sleep)
    adapter2 = UnifiedLLMAdapter(
        cfg, pacer=pacer2, transport=httpx.MockTransport(handler_daily), max_retries=3
    )
    ledger2 = LLMCallLedger()
    try:
        with pytest.raises(DailyQuotaExhaustedError):
            await adapter2.generate_structured_with_telemetry(
                _sample_request(),
                budget=DeadlineBudget.start_for_thread(total_budget_s=112.0),
                ledger=ledger2,
            )
        assert daily_calls == 1
        assert ledger2.llm_calls == 1
        assert ledger2.daily_quota_exhausted is True
        assert pacer2.is_daily_exhausted() is True
    finally:
        await adapter2.aclose()


async def test_503_outage_rate_limit_deadline_and_cancellation_release_semaphore() -> None:
    assert parse_reset_duration_s("1m30s") == pytest.approx(90.0)
    assert parse_reset_duration_s("450ms") == pytest.approx(0.45)

    # 1. Transient 503 outage exhausts bounded retries cleanly
    cfg = Settings(_env_file=None, LLM_PROVIDER="groq", LLM_MODEL="openai/gpt-oss-20b", LLM_API_KEY="gsk_12345")
    pacer = ProviderRatePacer(provider="groq", max_concurrency=1, sleep_fn=lambda _s: asyncio.sleep(0))
    adapter = UnifiedLLMAdapter(
        cfg,
        pacer=pacer,
        transport=httpx.MockTransport(lambda _r: httpx.Response(503, text="unavailable")),
        max_retries=1,
    )
    try:
        with pytest.raises(LLMProviderError):
            await adapter.generate_structured_with_telemetry(
                _sample_request(),
                budget=DeadlineBudget.start_for_thread(total_budget_s=112.0),
            )
    finally:
        await adapter.aclose()

    # 2. Pacer wait exceeding deadline raises RateLimitError without sleeping
    clock_now = 100.0
    pacer_tight = ProviderRatePacer(
        provider="groq",
        rpm_limit=1,
        max_concurrency=1,
        clock=lambda: clock_now,
        sleep_fn=lambda _s: asyncio.sleep(0),
    )
    budget = DeadlineBudget.start_for_thread(
        total_budget_s=40.0,
        expect_customer_lookup=False,
        clock=lambda: clock_now,
    )  # 34s create_ticket + 1.5s margin = 35.5s reserved -> 4.5s discretionary
    await pacer_tight.acquire(estimated_tokens=500, budget=budget)
    pacer_tight.release()
    with pytest.raises(RateLimitError):
        await pacer_tight.acquire(estimated_tokens=500, budget=budget)

    # 3. CancelledError during HTTP call must release semaphore cleanly
    async def slow_handler(_req: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, json={})

    pacer_cancel = ProviderRatePacer(provider="groq", max_concurrency=1)
    adapter_cancel = UnifiedLLMAdapter(
        cfg, pacer=pacer_cancel, transport=httpx.MockTransport(slow_handler)
    )
    try:
        task = asyncio.create_task(
            adapter_cancel.generate_structured_with_telemetry(
                _sample_request(), budget=DeadlineBudget.start_for_thread()
            )
        )
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # Semaphore must be free again
        await asyncio.wait_for(
            pacer_cancel.acquire(estimated_tokens=100, budget=DeadlineBudget.start_for_thread()),
            timeout=1.0,
        )
        pacer_cancel.release()
    finally:
        await adapter_cancel.aclose()


async def test_concurrent_rate_limit_admission_bounds_parallelism() -> None:
    active = 0
    max_seen = 0

    async def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal active, max_seen
        active += 1
        max_seen = max(max_seen, active)
        await asyncio.sleep(0.03)
        active -= 1
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(_valid_llm_payload())}}],
                "usage": {"prompt_tokens": 400, "completion_tokens": 100},
            },
        )

    cfg = Settings(_env_file=None, LLM_PROVIDER="groq", LLM_MODEL="openai/gpt-oss-20b", LLM_API_KEY="gsk_12345")
    pacer = ProviderRatePacer(provider="groq", rpm_limit=50, tpm_limit=50_000, max_concurrency=2)
    adapter = UnifiedLLMAdapter(cfg, pacer=pacer, transport=httpx.MockTransport(handler))
    try:
        await asyncio.gather(
            *[
                adapter.generate_structured_with_telemetry(
                    _sample_request(), budget=DeadlineBudget.start_for_thread()
                )
                for _ in range(5)
            ]
        )
        assert max_seen <= 2
    finally:
        await adapter.aclose()


async def test_quota_classification_distinguishes_temporary_unknown_long_reset_and_gemini_rpm_vs_rpd() -> None:
    # 1. >180s reset WITHOUT confirmed daily semantics must NOT permanently disable provider
    clock_now = 1000.0
    pacer = ProviderRatePacer(
        provider="openrouter",
        clock=lambda: clock_now,
        sleep_fn=lambda _s: asyncio.sleep(0),
    )
    kind = pacer.observe_rate_limit_headers(
        {"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "240s"},
        status_code=429,
        body_text="temporary upstream cooldown",
    )
    assert kind == "unknown_restriction"
    assert pacer.is_daily_exhausted() is False
    # Current request exceeding deadline raises RateLimitError cleanly (no daily exhaustion lock)
    with pytest.raises(RateLimitError):
        await pacer.acquire(
            estimated_tokens=300,
            budget=DeadlineBudget.start_for_thread(total_budget_s=112.0, clock=lambda: clock_now),
        )
    # Once reset window passes, subsequent thread resumes seamlessly!
    clock_now += 245.0
    await pacer.acquire(
        estimated_tokens=300,
        budget=DeadlineBudget.start_for_thread(total_budget_s=112.0, clock=lambda: clock_now),
    )
    pacer.release()

    # 2. Gemini 429 RPM QuotaFailure ('You exceeded your current quota' + GenerateRequestsPerMinute...)
    # must extract RetryInfo delay and remain temporary (NOT DailyQuotaExhaustedError!)
    gemini_rpm_429 = json.dumps(
        {
            "error": {
                "code": 429,
                "message": "You exceeded your current quota, please check your plan and billing details.",
                "status": "RESOURCE_EXHAUSTED",
                "details": [
                    {
                        "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                        "violations": [
                            {
                                "quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                                "quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier",
                                "quotaValue": "15",
                            }
                        ],
                    },
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "2s"},
                ],
            }
        }
    )
    calls = 0
    g_clock = 500.0
    g_sleeps: list[float] = []

    async def g_sleep(sec: float) -> None:
        nonlocal g_clock
        g_sleeps.append(sec)
        g_clock += sec

    def gemini_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, text=gemini_rpm_429)
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": json.dumps(_valid_llm_payload())}]}}],
                "usageMetadata": {"promptTokenCount": 500, "candidatesTokenCount": 100},
            },
        )

    cfg = Settings(_env_file=None, LLM_PROVIDER="gemini", LLM_MODEL="gemini-2.5-flash-lite", LLM_API_KEY="AIza_fake")
    g_pacer = ProviderRatePacer(provider="gemini", clock=lambda: g_clock, sleep_fn=g_sleep)
    g_adapter = UnifiedLLMAdapter(cfg, pacer=g_pacer, transport=httpx.MockTransport(gemini_handler))
    g_ledger = LLMCallLedger()
    try:
        resp, made, retries = await g_adapter.generate_structured_with_telemetry(
            _sample_request(),
            budget=DeadlineBudget.start_for_thread(total_budget_s=112.0, clock=lambda: g_clock),
            ledger=g_ledger,
        )
        assert made == 2 and retries == 1
        assert g_pacer.is_daily_exhausted() is False
        assert g_sleeps and g_sleeps[0] >= 2.0
        assert resp.parsed_json["intent"] == "service_booking"
    finally:
        await g_adapter.aclose()

    # 3. Gemini 429 RPD QuotaFailure (GenerateRequestsPerDayPerProjectPerModel-FreeTier) IS daily_confirmed
    gemini_rpd_429 = gemini_rpm_429.replace("GenerateRequestsPerMinute", "GenerateRequestsPerDay")
    g_pacer2 = ProviderRatePacer(provider="gemini")
    g_adapter2 = UnifiedLLMAdapter(
        cfg,
        pacer=g_pacer2,
        transport=httpx.MockTransport(lambda _r: httpx.Response(429, text=gemini_rpd_429)),
    )
    g_ledger2 = LLMCallLedger()
    try:
        with pytest.raises(DailyQuotaExhaustedError):
            await g_adapter2.generate_structured_with_telemetry(
                _sample_request(), budget=DeadlineBudget.start_for_thread(), ledger=g_ledger2
            )
        assert g_ledger2.daily_quota_exhausted is True
        assert g_ledger2.restriction_kind == "daily_confirmed"
    finally:
        await g_adapter2.aclose()


async def test_pacer_continuous_leaky_bucket_avoids_redundant_60s_cliff() -> None:
    clock_now = 1000.0
    sleeps: list[float] = []

    async def v_sleep(sec: float) -> None:
        nonlocal clock_now
        sleeps.append(sec)
        clock_now += sec

    pacer = ProviderRatePacer(
        provider="groq",
        rpm_limit=30,
        tpm_limit=8000,
        clock=lambda: clock_now,
        sleep_fn=v_sleep,
    )
    # Simulate server reporting 1000 remaining tokens out of 8000 TPM (refill 133.33 tok/s)
    pacer.observe_rate_limit_headers(
        {
            "x-ratelimit-limit-tokens": "8000",
            "x-ratelimit-remaining-tokens": "1000",
            "x-ratelimit-reset-tokens": "52.5s",
        }
    )
    budget = DeadlineBudget.start_for_thread(total_budget_s=112.0, clock=lambda: clock_now)
    # Requesting 3000 tokens needs 2000 refill -> ~15s + 0.75s buffer (much less than 52.5s!)
    await pacer.acquire(estimated_tokens=3000, budget=budget)
    pacer.release()
    assert len(sleeps) == 1
    assert 15.0 <= sleeps[0] <= 17.0

    # Short Groq leaky-bucket TPD message ("Please try again in 15s") must recover instead of permanently disabling
    payload_tpd_short = json.dumps(
        {
            "error": {
                "message": "Rate limit reached for tokens per day (TPD): Limit 200000, Used 199500. Please try again in 15s."
            }
        }
    )
    retry_s, scope = parse_reset_duration_s("15s"), None
    from app.llm.pacer import inspect_quota_payload

    retry_s, scope = inspect_quota_payload(payload_tpd_short, status_code=429)
    assert retry_s == pytest.approx(15.0)
    assert scope == "temporary"


async def test_pacer_reconciles_overestimated_tokens_and_guards_stalled_clock() -> None:
    clock_now = 200.0
    pacer = ProviderRatePacer(
        provider="groq",
        rpm_limit=10,
        tpm_limit=7500,
        clock=lambda: clock_now,
        sleep_fn=lambda _s: asyncio.sleep(0),
    )
    budget = DeadlineBudget.start_for_thread(total_budget_s=112.0, clock=lambda: clock_now)

    # Reserve 4200, then reconcile actual to 620 -> next 4200 call fits cleanly under 7500!
    await pacer.acquire(estimated_tokens=4200, budget=budget)
    pacer.record_usage(actual_tokens=620, reserved_estimate=4200)
    pacer.release()

    await pacer.acquire(estimated_tokens=4200, budget=budget)
    pacer.record_usage(actual_tokens=620, reserved_estimate=4200)
    pacer.release()

    # Non-advancing sleep must fail fast rather than spin indefinitely
    pacer_stalled = ProviderRatePacer(
        provider="groq",
        rpm_limit=1,
        clock=lambda: clock_now,
        sleep_fn=lambda _s: asyncio.sleep(0),
    )
    await pacer_stalled.acquire(estimated_tokens=500, budget=budget)
    pacer_stalled.release()
    with pytest.raises(RateLimitError, match="clock did not advance"):
        await pacer_stalled.acquire(estimated_tokens=500, budget=budget)
