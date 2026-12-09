"""Dependency container and lifecycle wiring for the agent application."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import Engine

from app.config import Settings, get_settings
from app.logging import configure_logging
from app.storage.database import (
    build_engine,
    build_session_factory,
    check_database_health,
    run_migrations,
)
from app.storage.repository import WorkspaceRepository


@dataclass
class AppContainer:
    """Holds initialized runtime dependencies with strict grading/workspace decoupling."""

    settings: Settings
    logger: logging.Logger
    workspace_engine: Engine | None = None
    workspace_repo: WorkspaceRepository | None = None

    @classmethod
    def create(cls, settings: Settings | None = None) -> "AppContainer":
        """Build container without forcing database setup unless workspace is enabled."""
        cfg = settings or get_settings()
        secrets = [
            cfg.llm_api_key.get_secret_value(),
            cfg.database_url.get_secret_value(),
        ]
        logger = configure_logging(cfg.log_level, explicit_secrets=secrets)

        engine: Engine | None = None
        repo: WorkspaceRepository | None = None
        if cfg.workspace_enabled:
            engine = build_engine(cfg.effective_database_url)
            run_migrations(engine)
            repo = WorkspaceRepository(build_session_factory(engine))
            logger.info(
                "Workspace persistence initialized",
                extra={"extra_data": {"database": cfg.safe_summary()["database_url"]}},
            )
        else:
            logger.info("Workspace persistence disabled (stateless grading mode)")

        return cls(
            settings=cfg,
            logger=logger,
            workspace_engine=engine,
            workspace_repo=repo,
        )

    def check_workspace_ready(self) -> str:
        """Return 'disabled', 'ok', or raise on workspace DB check failure."""
        if not self.settings.workspace_enabled or self.workspace_engine is None:
            return "disabled"
        check_database_health(self.workspace_engine)
        return "ok"

    def close(self) -> None:
        """Dispose optional SQLAlchemy connection pool cleanly on shutdown."""
        if self.workspace_engine is not None:
            self.workspace_engine.dispose()
