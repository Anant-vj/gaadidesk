"""Persistence and Alembic migration tests for SQLite workspace repository."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import inspect, text

from app.schemas.internal import (
    AdvisorMetadata,
    CRMSnapshot,
    EngineResult,
    EvidenceSpan,
    TelemetryRecord,
)
from app.schemas.official import ThreadInput, TicketOutput
from app.storage.database import build_engine, build_session_factory, run_migrations
from app.storage.repository import WorkspaceRepository


def _thread(tid: str = "D001") -> ThreadInput:
    return ThreadInput.model_validate(
        {
            "thread_id": tid,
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
                    "text": "Kal subah Dzire service karwani hai",
                }
            ],
        }
    )


def _engine_result(tid: str = "D001") -> EngineResult:
    ticket = TicketOutput.model_validate(
        {
            "thread_id": tid,
            "customer_id": "C0004",
            "intent": "service_booking",
            "vehicle": {"model": "Maruti Dzire", "reg_number": "KA51JX1253"},
            "issue_category": "periodic_service",
            "urgency": "high",
            "mood": "neutral",
            "requested_slot": {"date": "2027-01-14", "window": "morning"},
            "booking": {"status": "booked", "slot_id": "S0114M", "ticket_id": "T00001"},
            "escalation": {"escalate": False, "reason": "none"},
            "sales_lead": {"is_lead": False, "interest": "none", "evidence": []},
            "injection_detected": False,
            "needs_human": False,
            "usage": {"llm_calls": 1, "prompt_tokens": 800, "completion_tokens": 150},
        }
    )
    meta = AdvisorMetadata(
        next_step_label="Slot Booked",
        next_step_summary="Confirmed morning slot on 14 Jan.",
        plain_explanation="Customer asked for tomorrow morning service.",
        reply_draft="Ji sir, kal subah ka slot book ho gaya hai.",
        evidence_spans=[
            EvidenceSpan(
                field_name="requested_slot",
                message_id="m1",
                start_char=0,
                end_char=9,
                quote="Kal subah",
                source_type="customer_quote",
                explanation="Tomorrow morning relative to 13 Jan.",
            )
        ],
        crm_snapshot=CRMSnapshot(
            customer_id="C0004",
            customer_name="Venkatesh Singh",
            vehicle_count=1,
        ),
        telemetry=TelemetryRecord(
            provider="gemini",
            model="gemini-2.5-flash-lite",
            llm_calls=1,
            retries=0,
            reported_prompt_tokens=800,
            reported_completion_tokens=150,
            tokens_estimated=False,
            processing_latency_ms=420,
            tool_latency_ms=1100,
            execution_outcome="confirmed",
        ),
    )
    return EngineResult(ticket=ticket, advisor_meta=meta)


def test_alembic_migrations_and_sqlite_foreign_keys(tmp_path: Path) -> None:
    db_path = tmp_path / "alembic_test.db"
    engine = build_engine(f"sqlite:///{db_path.as_posix()}")
    run_migrations(engine)

    tables = set(inspect(engine).get_table_names())
    assert {
        "demo_sessions",
        "workspace_conversations",
        "processed_thread_results",
        "advisor_workspace_actions",
        "evidence_references",
        "processing_telemetry",
        "alembic_version",
    }.issubset(tables)

    with engine.connect() as conn:
        fk_enabled = conn.execute(text("PRAGMA foreign_keys")).scalar_one()
        assert fk_enabled == 1
    engine.dispose()


def test_repository_persists_advisor_actions_and_enforces_session_isolation(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "repo_test.db"
    engine = build_engine(f"sqlite:///{db_path.as_posix()}")
    run_migrations(engine)
    repo = WorkspaceRepository(build_session_factory(engine))

    sess_a = repo.create_session(label="Reviewer A")
    sess_b = repo.create_session(label="Reviewer B")

    conv_a = repo.upsert_conversation(
        session_id=sess_a.id, thread=_thread("D001"), queue_bucket="booked"
    )
    conv_b = repo.upsert_conversation(
        session_id=sess_b.id, thread=_thread("D001"), queue_bucket="pending"
    )
    assert conv_a.id != conv_b.id

    repo.save_processing_result(conversation_id=conv_a.id, result=_engine_result("D001"))
    repo.update_advisor_action(
        session_id=sess_a.id,
        thread_id="D001",
        assigned_advisor="Asha",
        handover_status="handed_over",
        handover_notes="Customer arriving at 9:30 AM",
        edited_reply_draft="Edited draft text",
        reply_marked_handled=True,
        sales_followup_status="not_applicable",
    )

    # Fresh repository instance verifies real SQLite durability
    fresh_repo = WorkspaceRepository(build_session_factory(engine))
    detail_a = fresh_repo.get_conversation_detail(session_id=sess_a.id, thread_id="D001")
    detail_b = fresh_repo.get_conversation_detail(session_id=sess_b.id, thread_id="D001")

    assert detail_a is not None and detail_b is not None
    assert detail_a["latest_result"]["ticket"]["booking"]["slot_id"] == "S0114M"
    assert detail_a["latest_result"]["evidence_count"] == 1
    assert detail_a["advisor_action"]["assigned_advisor"] == "Asha"
    assert detail_a["advisor_action"]["reply_marked_handled"] is True

    # Session B must remain untouched
    assert detail_b["latest_result"] is None
    assert detail_b["advisor_action"]["assigned_advisor"] is None
    assert detail_b["advisor_action"]["handover_status"] == "none"

    # Deleting Session A cascades without affecting Session B
    assert fresh_repo.delete_session(sess_a.id) is True
    assert fresh_repo.get_conversation_detail(session_id=sess_a.id, thread_id="D001") is None
    assert fresh_repo.get_conversation_detail(session_id=sess_b.id, thread_id="D001") is not None
    engine.dispose()
