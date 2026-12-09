"""Optional workspace persistence package (decoupled from grading POST /process)."""

from app.storage.database import (
    build_engine,
    build_session_factory,
    check_database_health,
    run_migrations,
)
from app.storage.models import (
    AdvisorWorkspaceAction,
    Base,
    DemoSession,
    EvidenceReference,
    ProcessedThreadResult,
    ProcessingTelemetry,
    WorkspaceConversation,
)
from app.storage.repository import WorkspaceRepository

__all__ = [
    "AdvisorWorkspaceAction",
    "Base",
    "DemoSession",
    "EvidenceReference",
    "ProcessedThreadResult",
    "ProcessingTelemetry",
    "WorkspaceConversation",
    "WorkspaceRepository",
    "build_engine",
    "build_session_factory",
    "check_database_health",
    "run_migrations",
]
