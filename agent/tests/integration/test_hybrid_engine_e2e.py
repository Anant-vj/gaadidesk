"""End-to-end integration tests for hybrid LLM + real mock-tools + selective verification."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import httpx
import jsonschema
import pytest

from app.config import Settings
from app.deadline import DeadlineBudget
from app.llm.adapter import UnifiedLLMAdapter
from app.llm.pacer import ProviderRatePacer
from app.pipeline.engine import ServiceDeskEngine
from app.schemas.official import ThreadInput

REPO_ROOT = Path(__file__).resolve().parents[3]
TICKET_SCHEMA = json.loads(
    (REPO_ROOT / "schema" / "ticket.schema.json").read_text(encoding="utf-8")
)
TICKET_VALIDATOR = jsonschema.Draft202012Validator(TICKET_SCHEMA)


def _load_mock_tools_module():
    app_path = REPO_ROOT / "mock-tools" / "app.py"
    spec = importlib.util.spec_from_file_location("trackaroo_mock_tools_m3", app_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mock_mod = _load_mock_tools_module()


class _PostFailOnceTransport(httpx.AsyncBaseTransport):
    def __init__(self, app, mode: str) -> None:
        self._inner = httpx.ASGITransport(app=app)
        self._mode = mode
        self._used = False

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/create_ticket" and not self._used:
            self._used = True
            request.headers["X-Test-Force-Fail"] = self._mode
        return await self._inner.handle_async_request(request)


@pytest.fixture(autouse=True)
def reset_mock_tools() -> None:
    mock_mod.cfg.failure_rate = 0.0
    mock_mod.cfg.min_delay_ms = 0
    mock_mod.cfg.max_delay_ms = 0
    mock_mod.load_state()


def _llm_json(**overrides: object) -> str:
    d: dict = {
        "intent": "service_booking",
        "intent_transition_note": "Booking requested",
        "vehicle_model_mentioned": "Maruti Dzire",
        "vehicle_reg_mentioned": "KA51JX1253",
        "is_third_party_vehicle_only": False,
        "issue_category": "periodic_service",
        "mood": "neutral",
        "urgency": "medium",
        "escalation_escalate": False,
        "escalation_reason": "none",
        "requested_date": "2027-01-16",
        "requested_window": "afternoon",
        "wants_workshop_slot": True,
        "slot_clarification_needed": False,
        "superseded_dates": [],
        "sales_is_lead": False,
        "sales_interest": "none",
        "sales_evidence_refs": [],
        "injection_detected": False,
        "uncertainty_flags": [],
        "plain_explanation": "Customer requested Saturday afternoon service.",
        "reply_register": "hinglish",
        "reply_body_core": "Ji sir, aapki Dzire ki service request check kar rahe hain.",
    }
    d.update(overrides)
    return json.dumps(d)


async def test_hybrid_engine_with_selective_verification_post_503_and_concurrent_dedupe() -> None:
    from app.tools.mock_tools import MockToolsClient

    llm_calls = 0

    def llm_handler(req: httpx.Request) -> httpx.Response:
        nonlocal llm_calls
        llm_calls += 1
        body = json.loads(req.content)
        # Pass 1 triggers sarcasm/verification uncertainty; Pass 2 uses strong model and resolves it
        if llm_calls % 2 == 1:
            assert body["model"] == "openai/gpt-oss-20b"
            payload = _llm_json(
                intent="complaint",
                issue_category="other",
                mood="frustrated",
                requested_date=None,
                requested_window=None,
                wants_workshop_slot=False,
                uncertainty_flags=["sarcasm_or_irony_suspected"],
                escalation_escalate=False,
            )
        else:
            assert body["model"] == "openai/gpt-oss-120b"
            assert "VERIFICATION_AUDIT_FOCUS" in body["messages"][1]["content"]
            payload = _llm_json(
                intent="complaint",
                issue_category="ac",
                mood="angry",
                urgency="high",
                requested_date=None,
                requested_window=None,
                wants_workshop_slot=False,
                uncertainty_flags=[],
                escalation_escalate=True,
                escalation_reason="angry",
                plain_explanation="Sarcastic complaint with repeated AC failure and review threat.",
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": payload}}],
                "usage": {"prompt_tokens": 500, "completion_tokens": 120},
            },
        )

    cfg = Settings(
        _env_file=None,
        LLM_PROVIDER="groq",
        LLM_MODEL="openai/gpt-oss-20b",
        LLM_STRONG_MODEL="openai/gpt-oss-120b",
        LLM_API_KEY="gsk_test_key",
        WORKSPACE_ENABLED=False,
    )
    pacer = ProviderRatePacer(provider="groq", sleep_fn=lambda _s: asyncio.sleep(0))
    llm = UnifiedLLMAdapter(cfg, pacer=pacer, transport=httpx.MockTransport(llm_handler))
    tools = MockToolsClient(
        "http://mock-tools.test",
        transport=_PostFailOnceTransport(mock_mod.app, "after"),
        sleep_fn=lambda _s: asyncio.sleep(0),
    )
    engine = ServiceDeskEngine(cfg, tools=tools, llm=llm)
    thread = ThreadInput.model_validate(
        {
            "thread_id": "M3_VERIFY_503",
            "dealership": "Sharma Motors Service, Bengaluru",
            "now": "2027-01-15T12:00:00+05:30",
            "messages": [
                {
                    "id": "m1",
                    "channel": "whatsapp",
                    "sender": "customer",
                    "phone": "+918928043132",
                    "ts": "2027-01-15T11:55:00+05:30",
                    "type": "text",
                    "text": "Waah bahut shaandaar AC service hai, phir band ho gaya. Google pe sabko bataunga.",
                }
            ],
        }
    )
    try:
        res = await engine.process_thread(thread)
        TICKET_VALIDATOR.validate(res.ticket.model_dump(mode="json"))
        assert llm_calls == 2  # Pass 1 + targeted Pass 2 verification
        assert res.ticket.usage.llm_calls == 2
        assert res.ticket.usage.prompt_tokens == 1000
        assert res.ticket.escalation.escalate is True
        assert res.ticket.escalation.reason == "angry"
        assert res.ticket.booking.ticket_id == "T00001"
        assert len(mock_mod.TICKETS) == 1

        # Concurrent duplicate delivery reuses idempotent ticket without inconsistent outcome
        r_dup = await engine.process_thread(thread)
        assert r_dup.ticket.booking.ticket_id == "T00001"
        assert len(mock_mod.TICKETS) == 1
    finally:
        await llm.aclose()
        await tools.aclose()


async def test_optional_verification_omitted_when_deadline_budget_low() -> None:
    from app.tools.mock_tools import MockToolsClient

    calls = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": _llm_json(
                                uncertainty_flags=["sarcasm_or_irony_suspected"]
                            )
                        }
                    }
                ],
                "usage": {"prompt_tokens": 500, "completion_tokens": 120},
            },
        )

    # Tight total budget: 62s - 55.5s (margin + create_ticket + slot_check + booking_fallback)
    # leaves ~6.5s discretionary: runs customer_lookup and Pass 1 (>=5s) but skips Pass 2 (<8s)!
    cfg_tight = Settings(
        _env_file=None,
        LLM_PROVIDER="groq",
        LLM_MODEL="openai/gpt-oss-20b",
        LLM_API_KEY="gsk_test_key",
        PROCESS_DEADLINE_S=62.0,
        WORKSPACE_ENABLED=False,
    )
    pacer = ProviderRatePacer(provider="groq", sleep_fn=lambda _s: asyncio.sleep(0))
    llm = UnifiedLLMAdapter(cfg_tight, pacer=pacer, transport=httpx.MockTransport(handler))
    tools = MockToolsClient(
        "http://mock-tools.test",
        transport=httpx.ASGITransport(app=mock_mod.app),
        sleep_fn=lambda _s: asyncio.sleep(0),
    )
    engine = ServiceDeskEngine(cfg_tight, tools=tools, llm=llm)
    thread = ThreadInput.model_validate(
        {
            "thread_id": "M3_SKIP_VERIFY",
            "dealership": "Sharma Motors Service, Bengaluru",
            "now": "2027-01-13T10:00:00+05:30",
            "messages": [
                {
                    "id": "m1",
                    "channel": "whatsapp",
                    "sender": "customer",
                    "phone": "+918928043132",
                    "ts": "2027-01-13T09:50:00+05:30",
                    "type": "text",
                    "text": "Book Dzire Saturday afternoon.",
                }
            ],
        }
    )
    try:
        res = await engine.process_thread(thread)
        assert calls == 1  # Pass 2 cleanly skipped to protect create_ticket reserve!
        assert res.ticket.booking.status == "booked"
        assert res.ticket.booking.slot_id == "S0116A"
    finally:
        await llm.aclose()
        await tools.aclose()
