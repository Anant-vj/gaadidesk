"""FastAPI endpoint tests covering health, readiness, strict 422, honest 501, and mode isolation."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _valid_thread() -> dict:
    return {
        "thread_id": "T_M1_01",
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
    with TestClient(create_app(cfg)) as client:
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"
        assert h.json()["engine_ready"] is False

        r = client.get("/ready")
        assert r.status_code == 200
        assert r.json()["workspace_db"] == "disabled"
        assert r.json()["status"] == "ready"
        assert not db_file.exists()


def test_process_validates_strictly_and_returns_501_until_milestone_2() -> None:
    cfg = Settings(_env_file=None, WORKSPACE_ENABLED=False)
    with TestClient(create_app(cfg)) as client:
        ok_req = client.post("/process", json=_valid_thread())
        assert ok_req.status_code == 501
        assert ok_req.json()["error"] == "not_implemented"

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
    with TestClient(create_app(cfg)) as client:
        r = client.get("/ready")
        assert r.status_code == 200
        assert r.json()["workspace_db"] == "ok"
        assert db_file.exists()
