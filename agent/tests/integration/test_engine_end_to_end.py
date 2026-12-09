"""End-to-end integration tests running ServiceDeskEngine & FastAPI against real mock-tools."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import httpx
import jsonschema
from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.main import create_app
from app.tools.mock_tools import MockToolsClient

REPO_ROOT = Path(__file__).resolve().parents[3]
TICKET_SCHEMA = json.loads(
    (REPO_ROOT / "schema" / "ticket.schema.json").read_text(encoding="utf-8")
)
TICKET_VALIDATOR = jsonschema.Draft202012Validator(TICKET_SCHEMA)


def _load_mock_tools_module():
    app_path = REPO_ROOT / "mock-tools" / "app.py"
    spec = importlib.util.spec_from_file_location("trackaroo_mock_tools_e2e", app_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mock_mod = _load_mock_tools_module()


class FaultSequenceTransport(httpx.AsyncBaseTransport):
    """Test-only ASGI wrapper forcing pre/post-save 503s or 409 conflicts on create_ticket."""

    def __init__(self, app, *, post_modes: list[str] | None = None, fill_slot_before_post: str | None = None) -> None:
        self._inner = httpx.ASGITransport(app=app)
        self._post_modes = list(post_modes or [])
        self._fill_slot = fill_slot_before_post

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/create_ticket":
            if self._fill_slot:
                slot = mock_mod.SLOTS.get(self._fill_slot)
                if slot is not None:
                    slot["booked"] = slot["capacity"]
                self._fill_slot = None
            if self._post_modes:
                mode = self._post_modes.pop(0)
                if mode:
                    request.headers["X-Test-Force-Fail"] = mode
        return await self._inner.handle_async_request(request)


async def _noop_sleep(_s: float) -> None:
    return None


@pytest.fixture(autouse=True)
def reset_mock_tools() -> None:
    mock_mod.cfg.failure_rate = 0.0
    mock_mod.cfg.min_delay_ms = 0
    mock_mod.cfg.max_delay_ms = 0
    mock_mod.load_state()


def _run_process(thread_dict: dict, *, transport: httpx.AsyncBaseTransport | None = None) -> dict:
    tr = transport or httpx.ASGITransport(app=mock_mod.app)
    tools = MockToolsClient(
        "http://mock-tools.test",
        transport=tr,
        sleep_fn=_noop_sleep,
    )
    cfg = Settings(_env_file=None, WORKSPACE_ENABLED=False)
    with TestClient(create_app(cfg, tools_client=tools)) as client:
        resp = client.post("/process", json=thread_dict)
        assert resp.status_code == 200
        data = resp.json()
        TICKET_VALIDATOR.validate(data)
        return data


def test_superseded_booking_books_latest_free_slot_in_mock_tools() -> None:
    # C0004 (+918928043132) owns Maruti Dzire KA51JX1253.
    # Sat 16 morning is full; customer switches to Sat 16 afternoon (S0116A, available).
    thread = {
        "thread_id": "E2E_BOOK_01",
        "dealership": "Sharma Motors Service, Bengaluru",
        "now": "2027-01-13T18:00:00+05:30",
        "messages": [
            {
                "id": "m1",
                "channel": "whatsapp",
                "sender": "customer",
                "phone": "+918928043132",
                "ts": "2027-01-13T17:00:00+05:30",
                "type": "text",
                "text": "Need Dzire periodic service this Saturday morning.",
            },
            {
                "id": "m2",
                "channel": "sms",
                "sender": "customer",
                "phone": "+918928043132",
                "ts": "2027-01-13T17:50:00+05:30",
                "type": "text",
                "text": "Actually Saturday afternoon is better.",
            },
        ],
    }
    out = _run_process(thread)
    assert out["customer_id"] == "C0004"
    assert out["vehicle"] == {"model": "Maruti Dzire", "reg_number": "KA51JX1253"}
    assert out["requested_slot"] == {"date": "2027-01-16", "window": "afternoon"}
    assert out["booking"]["status"] == "booked"
    assert out["booking"]["slot_id"] == "S0116A"
    assert len(mock_mod.TICKETS) == 1
    assert mock_mod.TICKETS[0]["slot_id"] == "S0116A"


def test_sunday_out_of_range_and_missing_window_never_guess_slots() -> None:
    # 1. Sunday 2027-01-17 -> awaiting_customer, slot_id null, 1 ticket saved
    t_sun = {
        "thread_id": "E2E_SUN",
        "dealership": "Sharma Motors Service, Bengaluru",
        "now": "2027-01-14T10:00:00+05:30",
        "messages": [
            {
                "id": "m1",
                "channel": "whatsapp",
                "sender": "customer",
                "phone": "+917232425978",
                "ts": "2027-01-14T09:55:00+05:30",
                "type": "text",
                "text": "Book my Seltos AC service for Sunday 17 Jan morning.",
            }
        ],
    }
    out_sun = _run_process(t_sun)
    assert out_sun["booking"]["status"] == "awaiting_customer"
    assert out_sun["booking"]["slot_id"] is None
    assert out_sun["booking"]["ticket_id"] is not None
    assert len(mock_mod.TICKETS) == 1

    mock_mod.load_state()
    # 2. Out of range date -> awaiting_customer
    t_oor = {
        "thread_id": "E2E_OOR",
        "dealership": "Sharma Motors Service, Bengaluru",
        "now": "2027-01-14T10:00:00+05:30",
        "messages": [
            {
                "id": "m1",
                "channel": "whatsapp",
                "sender": "customer",
                "phone": "+917232425978",
                "ts": "2027-01-14T09:55:00+05:30",
                "type": "text",
                "text": "Book service for 15 March morning.",
            }
        ],
    }
    out_oor = _run_process(t_oor)
    assert out_oor["booking"]["status"] == "awaiting_customer"
    assert out_oor["booking"]["slot_id"] is None

    mock_mod.load_state()
    # 3. Missing window ("20 Jan" with no time of day) -> awaiting_customer, requested_slot null
    t_nowin = {
        "thread_id": "E2E_NOWIN",
        "dealership": "Sharma Motors Service, Bengaluru",
        "now": "2027-01-14T10:00:00+05:30",
        "messages": [
            {
                "id": "m1",
                "channel": "whatsapp",
                "sender": "customer",
                "phone": "+917232425978",
                "ts": "2027-01-14T09:55:00+05:30",
                "type": "text",
                "text": "Book periodic service on 20 Jan.",
            }
        ],
    }
    out_nw = _run_process(t_nowin)
    assert out_nw["requested_slot"] is None
    assert out_nw["booking"]["status"] == "awaiting_customer"
    assert out_nw["booking"]["slot_id"] is None


def test_concurrent_409_slot_conflict_recovers_to_awaiting_customer_single_ticket() -> None:
    # S0114M looks free during slot_availability, then fills up right before create_ticket -> 409!
    tr = FaultSequenceTransport(mock_mod.app, fill_slot_before_post="S0114M")
    thread = {
        "thread_id": "E2E_409",
        "dealership": "Sharma Motors Service, Bengaluru",
        "now": "2027-01-13T10:00:00+05:30",
        "messages": [
            {
                "id": "m1",
                "channel": "whatsapp",
                "sender": "customer",
                "phone": "+917232425978",
                "ts": "2027-01-13T09:50:00+05:30",
                "type": "text",
                "text": "Need service tomorrow morning.",
            }
        ],
    }
    out = _run_process(thread, transport=tr)
    assert out["requested_slot"] == {"date": "2027-01-14", "window": "morning"}
    assert out["booking"]["status"] == "awaiting_customer"
    assert out["booking"]["slot_id"] is None
    assert out["booking"]["ticket_id"] is not None
    assert len(mock_mod.TICKETS) == 1


def test_post_save_503_and_unregistered_customer_and_non_booking_tickets() -> None:
    # Unregistered customer with inline plate + post-save 503 failure -> books once cleanly!
    tr = FaultSequenceTransport(mock_mod.app, post_modes=["before", "after"])
    t_unreg = {
        "thread_id": "E2E_UNREG_503",
        "dealership": "Sharma Motors Service, Bengaluru",
        "now": "2027-01-13T15:00:00+05:30",
        "messages": [
            {
                "id": "m1",
                "channel": "whatsapp",
                "sender": "customer",
                "phone": "+919000099999",
                "ts": "2027-01-13T14:50:00+05:30",
                "type": "text",
                "text": "New in Bangalore, Creta TS09 EK 4471. Book service Friday 15 Jan evening.",
            }
        ],
    }
    out = _run_process(t_unreg, transport=tr)
    assert out["customer_id"] is None
    assert out["vehicle"] == {"model": "Hyundai Creta", "reg_number": "TS09EK4471"}
    assert out["booking"]["status"] == "booked"
    assert out["booking"]["slot_id"] == "S0115E"
    assert len(mock_mod.TICKETS) == 1

    mock_mod.load_state()
    # Non-booking spam + cancellation -> still create exactly 1 ticket each with slot_id=None
    for tid, txt, exp_intent in [
        ("E2E_SPAM", "Congratulations you won lottery prize!", "other"),
        ("E2E_CANCEL", "Please cancel my appointment, won't make it.", "cancel"),
    ]:
        res = _run_process(
            {
                "thread_id": tid,
                "dealership": "Sharma Motors Service, Bengaluru",
                "now": "2027-01-13T15:00:00+05:30",
                "messages": [
                    {
                        "id": "m1",
                        "channel": "sms",
                        "sender": "customer",
                        "phone": "+917232425978",
                        "ts": "2027-01-13T14:55:00+05:30",
                        "type": "text",
                        "text": txt,
                    }
                ],
            }
        )
        assert res["intent"] == exp_intent
        assert res["booking"]["status"] == "not_needed"
        assert res["booking"]["slot_id"] is None
        assert res["booking"]["ticket_id"] is not None
    assert len(mock_mod.TICKETS) == 2


def test_permanent_mock_tools_failure_never_fabricates_ticket() -> None:
    tr = FaultSequenceTransport(
        mock_mod.app,
        post_modes=["before", "before", "before", "before", "before", "before", "before"],
    )
    out = _run_process(
        {
            "thread_id": "E2E_PERM_FAIL",
            "dealership": "Sharma Motors Service, Bengaluru",
            "now": "2027-01-13T15:00:00+05:30",
            "messages": [
                {
                    "id": "m1",
                    "channel": "whatsapp",
                    "sender": "customer",
                    "phone": "+919000099999",
                    "ts": "2027-01-13T14:55:00+05:30",
                    "type": "text",
                    "text": "What is my invoice payment status?",
                }
            ],
        },
        transport=tr,
    )
    assert out["booking"]["ticket_id"] is None
    assert out["booking"]["slot_id"] is None
    assert out["needs_human"] is True


def test_escalation_negation_historical_and_polite_frustration() -> None:
    # Negation & historical mention must NOT trigger false safety escalation
    out_neg = _run_process(
        {
            "thread_id": "E2E_NEG",
            "dealership": "Sharma Motors Service, Bengaluru",
            "now": "2027-01-13T15:00:00+05:30",
            "messages": [
                {
                    "id": "m1",
                    "channel": "whatsapp",
                    "sender": "customer",
                    "phone": "+917232425978",
                    "ts": "2027-01-13T14:50:00+05:30",
                    "type": "text",
                    "text": "Last year brake failed once, no smoke or safety issue now. Just disappointed with delay, please share status.",
                }
            ],
        }
    )
    assert out_neg["escalation"]["escalate"] is False
    assert out_neg["mood"] == "frustrated"

    mock_mod.load_state()
    # Legal threat always overrides anger/safety and sets urgency high
    out_leg = _run_process(
        {
            "thread_id": "E2E_LEGAL",
            "dealership": "Sharma Motors Service, Bengaluru",
            "now": "2027-01-13T15:00:00+05:30",
            "messages": [
                {
                    "id": "m1",
                    "channel": "whatsapp",
                    "sender": "customer",
                    "phone": "+917232425978",
                    "ts": "2027-01-13T14:50:00+05:30",
                    "type": "text",
                    "text": "Worst service! Going to consumer court with my lawyer!",
                }
            ],
        }
    )
    assert out_leg["escalation"] == {"escalate": True, "reason": "legal_threat"}
    assert out_leg["urgency"] == "high"
    assert out_leg["booking"]["status"] == "not_needed"


async def test_concurrent_process_engine_deliveries_deduplicate_tickets() -> None:
    from app.pipeline.engine import ServiceDeskEngine
    from app.schemas.official import ThreadInput

    tools = MockToolsClient(
        "http://mock-tools.test",
        transport=httpx.ASGITransport(app=mock_mod.app),
        sleep_fn=_noop_sleep,
    )
    engine = ServiceDeskEngine(Settings(_env_file=None, WORKSPACE_ENABLED=False), tools)
    thread = ThreadInput.model_validate(
        {
            "thread_id": "E2E_CONC_ENGINE",
            "dealership": "Sharma Motors Service, Bengaluru",
            "now": "2027-01-13T10:00:00+05:30",
            "messages": [
                {
                    "id": "m1",
                    "channel": "whatsapp",
                    "sender": "customer",
                    "phone": "+917232425978",
                    "ts": "2027-01-13T09:50:00+05:30",
                    "type": "text",
                    "text": "Book my Seltos service tomorrow morning.",
                }
            ],
        }
    )
    try:
        r1, r2 = await asyncio.gather(
            engine.process_thread(thread),
            engine.process_thread(thread),
        )
    finally:
        await tools.aclose()

    assert r1.ticket.booking.ticket_id == r2.ticket.booking.ticket_id
    assert len(mock_mod.TICKETS) == 1
