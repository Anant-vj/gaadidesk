from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from os import getenv
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url

from app.exceptions import MockToolsConflictError
from app.storage.models import DemoSession, utc_now
from app.tools.interface import CreateTicketPayload, CustomerProfile, ToolCallStats

from workspace.api import COOKIE, PREFIX, create_app
from workspace.config import DemoConfig
from workspace.models import Admission, DemoSlot, DemoTicket
from workspace.store import WorkspaceStore
from workspace.tools import ScopedTools


BROKER = "local-workspace-test-key-32-bytes"


@pytest.fixture
def demo_config(tmp_path):
    live_test_url = getenv("GAADIDESK_TEST_POSTGRES_URL")
    if not live_test_url:
        url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"

        def sqlite_config(**kwargs):
            return DemoConfig(_env_file=None, database_url=url, broker_secret=BROKER, secure_cookie=False, **kwargs)

        yield sqlite_config
        return

    base = make_url(live_test_url)
    if base.drivername != "postgresql+psycopg" or base.host != "127.0.0.1" or base.database != "gaadidesk_test":
        pytest.fail("Use a disposable loopback PostgreSQL database named gaadidesk_test")
    schema = f"gaadidesk_test_{uuid4().hex}"
    admin = create_engine(base)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped_url = base.update_query_dict({"options": f"-csearch_path={schema}"}).render_as_string(hide_password=False)

    def postgres_config(**kwargs):
        return DemoConfig(_env_file=None, database_url=scoped_url, broker_secret=BROKER, secure_cookie=False, **kwargs)

    try:
        yield postgres_config
    finally:
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def client(application, visitor="tests"):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://test",
                             headers={"X-Gaadidesk-Broker": BROKER, "X-Gaadidesk-Visitor": visitor})


async def start(browser):
    response = await browser.post(PREFIX + "/session", json={"version": "demo-v1"})
    assert response.status_code in (200, 201), response.text
    return response.json()


@pytest.mark.asyncio
async def test_companion_persists_actions_and_protects_cross_session(demo_config):
    settings = demo_config()
    app = create_app(settings)
    async with app.router.lifespan_context(app), client(app, "a") as a, client(app, "b") as b:
        first = await start(a)
        assert not first["live_enabled"]
        assert (await start(a))["revision"] == first["revision"]
        await start(b)
        header = {"Idempotency-Key": "save-example-001"}
        queue = (await a.get(PREFIX + "/conversations")).json()
        assert queue["counts"] == {"all": 5, "needs_attention": 3, "bookings": 1, "sales": 1, "handled": 0}
        found = (await a.get(PREFIX + "/conversations", params={"q": "Baleno", "filter": "bookings"})).json()
        row = found["items"][0]
        row_id = row["id"]
        resource = f"{PREFIX}/conversations/{row_id}"
        assert (await b.get(resource)).status_code == 404
        assert (await b.get(resource + "/handoff.txt")).status_code == 404
        assert (await b.patch(resource + "/actions", headers={"If-Match": "0"},
                              json={"type": "save_draft", "draft": "other scope"})).status_code == 404
        details = (await a.get(resource)).json()
        assert details["result"]["ticket"]["booking"]["ticket_id"] == "EXAMPLE-011"
        assert details["result"]["evidence"][0]["span"] is not None
        assert datetime.fromisoformat(row["updated_at"]) == datetime.fromisoformat(details["messages"][-1]["ts"])
        steps = (
            {"type": "save_draft", "draft": "Synthetic draft retained across restarts."},
            {"type": "assign", "assigned_to": "Asha Rao"},
            {"type": "handover", "assigned_to": "Workshop manager", "note": "Synthetic handover note"},
            {"type": "set_handled", "value": True},
        )
        for revision, command in enumerate(steps):
            response = await a.patch(resource + "/actions", headers={"If-Match": str(revision)}, json=command)
            assert response.status_code == 200, response.text
            assert response.json()["revision"] == revision + 1
        conflict = await a.patch(resource + "/actions", headers={"If-Match": "0"}, json=steps[-1])
        assert conflict.status_code == 412 and conflict.json()["revision"] == 4
        export = await a.get(resource + "/handoff.txt")
        assert export.status_code == 200 and "Synthetic handover note" in export.text
        assert "saved example" in export.text and "EXAMPLE-011" in export.text
        sales = (await a.get(PREFIX + "/conversations", params={"filter": "sales"})).json()["items"][0]["id"]
        assert (await a.patch(f"{PREFIX}/conversations/{sales}/actions", headers={"If-Match": "0"},
                              json={"type": "sales_followup", "status": "queued"})).status_code == 200
        body = {"source": "saved_example", "example_id": "booking"}
        admitted = await a.post(PREFIX + "/conversations", headers=header, json=body)
        assert admitted.status_code == 202 and admitted.json()["status"] == "completed"
        assert (await a.post(PREFIX + "/conversations", headers=header, json=body)).json()["id"] == admitted.json()["id"]
        assert (await a.post(PREFIX + "/conversations", headers=header,
                             json=body | {"example_id": "sales"})).status_code == 409
        assert (await b.get(PREFIX + f"/jobs/{admitted.json()['id']}")).status_code == 404
        assert (await a.post(PREFIX + "/conversations", headers={"Idempotency-Key": "live-unavailable"},
                             json={"source": "live_demo", "scenario_id": "booking"})).status_code == 503
        cookie = a.cookies.get(COOKIE)
        other_id = b.cookies.get(COOKIE)

    app = create_app(settings)
    async with app.router.lifespan_context(app), client(app, "a") as a, client(app, "b") as b:
        a.cookies.set(COOKIE, cookie)
        b.cookies.set(COOKIE, other_id)
        details = (await a.get(resource)).json()
        assert details["actions"]["draft"] == steps[0]["draft"]
        assert details["actions"]["assigned_to"] == "Workshop manager"
        assert details["actions"]["handled"]
        assert details["actions"]["handover_note"] == "Synthetic handover note"
        assert (await a.get(f"{PREFIX}/conversations/{sales}")).json()["actions"]["sales_followup"] == "queued"
        reset = {"Idempotency-Key": "reset-session-01"}
        assert (await a.post(PREFIX + "/session/reset", headers=reset, json={"revision": 0})).json()["revision"] == 1
        assert (await a.post(PREFIX + "/session/reset", headers=reset, json={"revision": 0})).json()["revision"] == 1
        assert (await a.get(resource)).status_code == 404
        assert (await a.get(PREFIX + "/conversations")).json()["counts"]["all"] == 5
        assert (await b.get(PREFIX + "/conversations")).json()["counts"]["all"] == 5
        a.cookies.set(COOKIE, cookie[:-1] + ("a" if cookie[-1] != "a" else "b"))
        assert (await a.get(PREFIX + "/conversations")).status_code == 401

        store = WorkspaceStore(settings)
        try:
            with store.sessions.begin() as db:
                db.get(DemoSession, cookie.split(".")[0]).last_active_at = utc_now() - timedelta(minutes=31)
        finally:
            store.engine.dispose()
        a.cookies.set(COOKIE, cookie)
        assert (await a.get(PREFIX + "/conversations")).status_code == 401
        assert (await start(a))["revision"] == 0
        assert (await a.get(PREFIX + "/conversations")).json()["counts"]["all"] == 5
        assert (await b.get(PREFIX + "/conversations")).json()["counts"]["all"] == 5


@pytest.mark.asyncio
async def test_live_companion_calls_shared_engine_with_mock_provider_and_demo_tools(demo_config):
    attempted = []

    def provider(request):
        attempted.append(request.url.host)
        return httpx.Response(503, json={"error": {"message": "Synthetic provider outage"}})

    settings = demo_config(gemini_key="synthetic-only-provider-credential", provider_request_cap=8)
    app = create_app(settings, provider_transport=httpx.MockTransport(provider), workers=False)
    async with app.router.lifespan_context(app), client(app) as a, client(app, "second") as b:
        assert (await start(a))["live_enabled"]
        await start(b)
        service = app.state.service
        service.adapter._max_retries = 0
        response = await a.post(PREFIX + "/conversations", headers={"Idempotency-Key": "live-test-one"},
                                json={"source": "live_demo", "scenario_id": "booking"})
        assert response.status_code == 202, response.text
        job = response.json()
        assert job["status"] == "queued"
        blocked = await b.post(PREFIX + "/conversations", headers={"Idempotency-Key": "live-budget-two"},
                               json={"source": "live_demo", "scenario_id": "booking"})
        assert blocked.status_code == 429
        reset = await a.post(PREFIX + "/session/reset", headers={"Idempotency-Key": "live-reset-one"},
                             json={"revision": 0})
        assert reset.status_code == 409
        assert await service.process_next()
        assert attempted == ["generativelanguage.googleapis.com"]
        assert (await a.get(f"{PREFIX}/jobs/{job['id']}")).json()["status"] == "completed"
        result = (await a.get(f"{PREFIX}/conversations/{job['conversation_id']}")).json()
        assert result["row"]["source"] == "live_demo"
        assert result["result"]["ticket"]["usage"]["llm_calls"] == 1
        with service.store.sessions() as db:
            tickets = db.scalars(select(DemoTicket)).all()
            assert len(tickets) == 1
            assert tickets[0].ticket_id == result["result"]["ticket"]["booking"]["ticket_id"]
            assert db.get(Admission, 1).requests_accounted == 1


@pytest.mark.asyncio
async def test_broker_limits_and_safe_validation(demo_config):
    app = create_app(demo_config())
    async with app.router.lifespan_context(app), client(app) as a:
        assert (await a.get(PREFIX + "/conversations", headers={"X-Gaadidesk-Broker": "bad"})).status_code == 404
        assert (await a.post(PREFIX + "/session", json={"version": "demo-v1", "padding": "x" * 13000})).status_code == 413
        invalid = await a.post(PREFIX + "/session", json={"version": "private-input-not-echoed"})
        assert invalid.status_code == 422 and "private-input-not-echoed" not in invalid.text
        assert (await a.post("/admin/reset", json={})).status_code == 404
        assert (await a.post("/process", json={})).status_code == 404


def mock_tool():
    path = Path(__file__).resolve().parents[2] / "mock-tools/app.py"
    spec = spec_from_file_location("original_workspace_parity_tools", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    module.cfg.failure_rate = module.cfg.min_delay_ms = module.cfg.max_delay_ms = 0
    return module


def payload(thread, slot):
    return CreateTicketPayload(thread_id=thread, customer_id=None, intent="service_booking", slot_id=slot,
                               summary="Synthetic test", escalate=False)


@pytest.mark.asyncio
async def test_demo_tool_parity_last_slot_failures_and_reset(demo_config):
    store = WorkspaceStore(demo_config())
    store.migrate()
    scope, _, _ = store.start(None, "tool-test-one")
    other, _, _ = store.start(None, "tool-test-two")
    original = mock_tool()
    profile = original.CUSTOMERS[0]
    original.SLOTS = {"parity": {"slot_id": "parity", "booked": 0, "capacity": 1, "date": "2027-01-26", "window": "morning"}}
    with store.atomic() as (db, _):
        for namespace in (scope, other):
            db.add(DemoSlot(session_id=namespace, **original.SLOTS["parity"]))
    steps = iter(["before", "after", None])
    demo = ScopedTools(store, scope, 0, fault=lambda: next(steps), profiles=[CustomerProfile.model_validate(profile)])
    independent = ScopedTools(store, other, 0)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=original.app), base_url="http://original") as reference:
        first = await reference.get("/customer_lookup", params={"phone": profile["phones"][0]})
        assert (await demo.lookup_by_phone(profile["phones"][0])).customer_id == first.json()["customer_id"]
        plate = profile["vehicles"][0]["reg_number"]
        assert (await demo.lookup_by_reg_number(plate)).customer_id == (
            await reference.get("/customer_lookup", params={"reg_number": plate})
        ).json()["customer_id"]
        name = profile["name"].split()[0]
        assert (await demo.lookup_by_name(name)).matches[0].customer_id == (
            await reference.get("/customer_lookup", params={"name": name})
        ).json()["matches"][0]["customer_id"]
        assert (await demo.check_slot_availability("2027-01-26", "morning")).slots[0].model_dump() == (
            await reference.get("/slot_availability", params={"date": "2027-01-26", "window": "morning"})
        ).json()
        body = payload("same-thread", "parity")
        raw = body.model_dump()
        headers = {"Idempotency-Key": "same-key"}
        before = await reference.post("/create_ticket", json=raw, headers=headers | {"X-Test-Force-Fail": "before"})
        assert before.status_code == 503 and before.json()["reason"] == "failed_before_commit"
        assert not (await reference.get("/admin/tickets")).json()["tickets"]
        after = await reference.post("/create_ticket", json=raw, headers=headers | {"X-Test-Force-Fail": "after"})
        assert after.status_code == 503 and after.json()["reason"] == "failed_after_commit"
        original_replay = (await reference.post("/create_ticket", json=raw, headers=headers)).json()
        stats = ToolCallStats()
        actual = await demo.create_ticket(body, idempotency_key="same-key", stats=stats)
        assert stats.http_503_count == 2 and stats.retries == 2
        assert actual.idempotent_replay == original_replay["idempotent_replay"]
        assert actual.slot_id == original_replay["slot_id"] and actual.status == original_replay["status"]
        assert (await reference.post("/create_ticket", json=payload("another", "parity").model_dump(),
                                     headers={"Idempotency-Key": "another"})).status_code == 409
        with pytest.raises(MockToolsConflictError):
            await ScopedTools(store, scope, 0).create_ticket(payload("another", "parity"), idempotency_key="another")
        assert (await independent.check_slot_availability("2027-01-26")).slots[0].remaining == 1
        assert (await independent.create_ticket(body, idempotency_key="same-key")).status == "booked"
        assert store.reset(scope, 0, "a-reset").revision == 1
        with store.sessions() as db:
            assert not db.scalars(select(DemoTicket).where(DemoTicket.session_id == scope)).all()
            assert len(db.scalars(select(DemoTicket).where(DemoTicket.session_id == other)).all()) == 1
    store.engine.dispose()


def test_concurrent_bookings_move_one_slot_once(demo_config):
    store = WorkspaceStore(demo_config())
    store.migrate()
    scope, _, _ = store.start(None, "parallel")
    tools = ScopedTools(store, scope, 0)

    def attempt(i):
        try:
            return tools._create_once(payload(str(i), "GD-19-morning"), str(i)).status
        except MockToolsConflictError:
            return "full"

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(attempt, [1, 2])) == ["booked", "full"]
    store.engine.dispose()
