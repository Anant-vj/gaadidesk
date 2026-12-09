"""FastAPI endpoint tests covering health, readiness, strict 422, POST /process, and mode isolation."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.deadline import DeadlineBudget
from app.main import create_app
from app.tools.interface import (
    CreateTicketPayload,
    CreateTicketResponse,
    CustomerMatchList,
    CustomerProfile,
    SlotAvailability,
    SlotCheckResult,
    ToolCallStats,
)


class _StubTools:
    """Minimal deterministic tools stub for pure HTTP contract tests."""

    async def lookup_by_phone(
        self, phone: str, *, budget: DeadlineBudget | None = None, stats: ToolCallStats | None = None
    ) -> CustomerProfile | None:
        return None

    async def lookup_by_reg_number(
        self, reg_number: str, *, budget: DeadlineBudget | None = None, stats: ToolCallStats | None = None
    ) -> CustomerProfile | None:
        return None

    async def lookup_by_name(
        self, name: str, *, budget: DeadlineBudget | None = None, stats: ToolCallStats | None = None
    ) -> CustomerMatchList:
        return CustomerMatchList(matches=[])

    async def check_slot_availability(
        self, date: str, window: str | None = None, *, budget: DeadlineBudget | None = None, stats: ToolCallStats | None = None
    ) -> SlotCheckResult:
        return SlotCheckResult(
            slots=[
                SlotAvailability(
                    slot_id="S0114M",
                    date=date,
                    window=window or "morning",
                    available=True,
                    remaining=3,
                )
            ]
        )

    async def create_ticket(
        self,
        payload: CreateTicketPayload,
        *,
        idempotency_key: str,
        budget: DeadlineBudget | None = None,
        stats: ToolCallStats | None = None,
    ) -> CreateTicketResponse:
        return CreateTicketResponse(
            ticket_id="T00001",
            slot_id=payload.slot_id,
            status="booked" if payload.slot_id else "open",
        )


def _valid_thread() -> dict:
    return {
        "thread_id": "T_M2_01",
        "dealership": "Sharma Motors Service, Bengaluru",
        "now": "2027-01-13T10:00:00+05:30",
        "messages": [
            {
                "id": "m1",
                "channel": "whatsapp",
                "sender": "customer",
                "phone": "+919800000001",
                "ts": "2027-01-13T09:50:00+05:30",
                "type": "text",
                "text": "Kal subah service karwani hai",
            }
        ],
    }


def test_stateless_grading_mode_creates_no_database_and_exposes_health(tmp_path: Path) -> None:
    db_file = tmp_path / "should_not_exist.db"
    cfg = Settings(
        _env_file=None,
        WORKSPACE_ENABLED=False,
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        LLM_API_KEY="",
    )
    with TestClient(create_app(cfg, tools_client=_StubTools())) as client:
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"
        assert h.json()["engine_ready"] is True

        r = client.get("/ready")
        assert r.status_code == 200
        assert r.json()["workspace_db"] == "disabled"
        assert r.json()["status"] == "ready"
        assert not db_file.exists()


def test_process_validates_strictly_and_returns_strict_ticket_json() -> None:
    cfg = Settings(_env_file=None, WORKSPACE_ENABLED=False)
    with TestClient(create_app(cfg, tools_client=_StubTools())) as client:
        ok_req = client.post("/process", json=_valid_thread())
        assert ok_req.status_code == 200
        body = ok_req.json()
        assert body["thread_id"] == "T_M2_01"
        assert body["booking"] == {
            "status": "booked",
            "slot_id": "S0114M",
            "ticket_id": "T00001",
        }
        assert "reply_draft" not in body
        assert "evidence_spans" not in body

        bad_extra = _valid_thread()
        bad_extra["unknown_key"] = True
        assert client.post("/process", json=bad_extra).status_code == 422

        bad_coercion = _valid_thread()
        bad_coercion["now"] = 1799834400
        assert client.post("/process", json=bad_coercion).status_code == 422


def test_workspace_mode_readiness_initializes_sqlite_db(tmp_path: Path) -> None:
    db_file = tmp_path / "workspace.db"
    cfg = Settings(
        _env_file=None,
        WORKSPACE_ENABLED=True,
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
    )
    with TestClient(create_app(cfg, tools_client=_StubTools())) as client:
        r = client.get("/ready")
        assert r.status_code == 200
        assert r.json()["workspace_db"] == "ok"
        assert db_file.exists()
