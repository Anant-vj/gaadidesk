"""Integration tests exercising MockToolsClient against the real mock-tools FastAPI app."""

from __future__ import annotations

import asyncio
import importlib.util
import random
from pathlib import Path

import httpx
import pytest

from app.deadline import DeadlineBudget
from app.exceptions import (
    MockToolsConflictError,
    MockToolsError,
    MockToolsUnavailableError,
)
from app.tools.interface import CreateTicketPayload, ToolCallStats
from app.tools.mock_tools import MockToolsClient, make_ticket_idempotency_key

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_mock_tools_module():
    app_path = REPO_ROOT / "mock-tools" / "app.py"
    spec = importlib.util.spec_from_file_location("trackaroo_mock_tools_app", app_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mock_mod = _load_mock_tools_module()


class InjectOnceForceFailTransport(httpx.AsyncBaseTransport):
    """Test-only ASGI wrapper injecting X-Test-Force-Fail on specific POST attempt(s)."""

    def __init__(self, app, fail_modes: list[str]) -> None:
        self._inner = httpx.ASGITransport(app=app)
        self._fail_modes = list(fail_modes)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/create_ticket" and self._fail_modes:
            mode = self._fail_modes.pop(0)
            if mode:
                request.headers["X-Test-Force-Fail"] = mode
        return await self._inner.handle_async_request(request)


async def _noop_sleep(_seconds: float) -> None:
    return None


@pytest.fixture(autouse=True)
def reset_mock_tools() -> None:
    mock_mod.cfg.failure_rate = 0.0
    mock_mod.cfg.min_delay_ms = 0
    mock_mod.cfg.max_delay_ms = 0
    mock_mod.load_state()


async def test_client_blocks_admin_and_disallowed_paths() -> None:
    transport = httpx.ASGITransport(app=mock_mod.app)
    async with MockToolsClient(
        "http://mock-tools.test", transport=transport, sleep_fn=_noop_sleep
    ) as client:
        with pytest.raises(MockToolsError, match="Blocked disallowed"):
            await client._request_with_retry(
                "POST",
                "/admin/reset",
                mandatory=False,
                operation_name="forbidden",
                max_attempts=1,
            )


async def test_lookup_slots_and_non_retryable_404_409() -> None:
    transport = httpx.ASGITransport(app=mock_mod.app)
    async with MockToolsClient(
        "http://mock-tools.test", transport=transport, sleep_fn=_noop_sleep
    ) as client:
        cust = await client.lookup_by_phone("+917232425978")
        assert cust is not None and cust.customer_id == "C0001"
        assert await client.lookup_by_phone("+910000000000") is None

        sunday = await client.check_slot_availability("2027-01-17", "morning")
        assert sunday.slots == [] and sunday.reason == "closed_sunday"

        out_range = await client.check_slot_availability("2027-03-01", "morning")
        assert out_range.slots == [] and out_range.reason == "out_of_range"

        # S0116M is full in slots.json -> immediate 409 conflict without blind retry
        stats = ToolCallStats()
        with pytest.raises(MockToolsConflictError):
            await client.create_ticket(
                CreateTicketPayload(
                    thread_id="T_FULL",
                    customer_id="C0001",
                    intent="service_booking",
                    slot_id="S0116M",
                    summary="test full slot",
                    escalate=False,
                ),
                idempotency_key=make_ticket_idempotency_key("T_FULL"),
                stats=stats,
            )
        assert stats.attempts == 1
        assert len(mock_mod.TICKETS) == 0

        # Recover cleanly by creating ticket with slot_id=None using same thread key
        created = await client.create_ticket(
            CreateTicketPayload(
                thread_id="T_FULL",
                customer_id="C0001",
                intent="service_booking",
                slot_id=None,
                summary="awaiting customer",
                escalate=False,
            ),
            idempotency_key=make_ticket_idempotency_key("T_FULL"),
        )
        assert created.slot_id is None
        assert len(mock_mod.TICKETS) == 1


async def test_pre_save_and_post_save_503_recovery_prevents_duplicates() -> None:
    # Attempt 1: fail BEFORE commit (503)
    # Attempt 2: fail AFTER commit (503) -- ticket saved in mock-tools!
    # Attempt 3: succeeds via idempotent replay -> EXACTLY 1 ticket!
    transport = InjectOnceForceFailTransport(mock_mod.app, ["before", "after"])
    stats = ToolCallStats()
    async with MockToolsClient(
        "http://mock-tools.test",
        transport=transport,
        rng=random.Random(1),
        sleep_fn=_noop_sleep,
    ) as client:
        res = await client.create_ticket(
            CreateTicketPayload(
                thread_id="T_503_RECOVER",
                customer_id="C0004",
                intent="service_booking",
                slot_id="S0114M",
                summary="service booking",
                escalate=False,
            ),
            idempotency_key=make_ticket_idempotency_key("T_503_RECOVER"),
            stats=stats,
        )
    assert res.idempotent_replay is True
    assert stats.attempts == 3
    assert stats.retries == 2
    assert stats.http_503_count == 2
    assert len(mock_mod.TICKETS) == 1
    assert mock_mod.TICKETS[0]["thread_id"] == "T_503_RECOVER"


async def test_concurrent_duplicate_deliveries_create_exactly_one_ticket() -> None:
    transport = httpx.ASGITransport(app=mock_mod.app)
    async with MockToolsClient(
        "http://mock-tools.test", transport=transport, sleep_fn=_noop_sleep
    ) as client:
        key = make_ticket_idempotency_key("T_CONCURRENT")
        payload = CreateTicketPayload(
            thread_id="T_CONCURRENT",
            customer_id="C0001",
            intent="service_booking",
            slot_id="S0114M",
            summary="concurrent delivery test",
            escalate=False,
        )
        r1, r2, r3 = await asyncio.gather(
            client.create_ticket(payload, idempotency_key=key),
            client.create_ticket(payload, idempotency_key=key),
            client.create_ticket(payload, idempotency_key=key),
        )
    assert r1.ticket_id == r2.ticket_id == r3.ticket_id
    assert len(mock_mod.TICKETS) == 1


async def test_permanent_503_marks_ambiguous_write_and_respects_deadline() -> None:
    transport = InjectOnceForceFailTransport(
        mock_mod.app, ["after", "after", "after", "after", "after", "after", "after"]
    )
    clock_now = 100.0

    def fake_clock() -> float:
        return clock_now

    async def advance_sleep(sec: float) -> None:
        nonlocal clock_now
        clock_now += sec

    budget = DeadlineBudget.start_for_thread(
        total_budget_s=12.0,
        serialization_margin_s=1.5,
        expect_customer_lookup=False,
        clock=fake_clock,
    )
    stats = ToolCallStats()
    async with MockToolsClient(
        "http://mock-tools.test",
        transport=transport,
        max_attempts_write=7,
        sleep_fn=advance_sleep,
    ) as client:
        with pytest.raises(MockToolsUnavailableError, match="ambiguous"):
            await client.create_ticket(
                CreateTicketPayload(
                    thread_id="T_PERM_503",
                    customer_id="C0001",
                    intent="service_booking",
                    slot_id=None,
                    summary="perm fail",
                    escalate=False,
                ),
                idempotency_key=make_ticket_idempotency_key("T_PERM_503"),
                budget=budget,
                stats=stats,
            )
    assert stats.attempts < 7  # Stopped early by monotonic deadline admission
