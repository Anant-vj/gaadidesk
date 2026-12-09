"""Dependency container and lifecycle wiring for the agent application."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import Engine

from app.config import Settings, get_settings
from app.llm.adapter import UnifiedLLMAdapter
from app.llm.interface import LLMProviderProtocol
from app.logging import configure_logging
from app.pipeline.engine import ServiceDeskEngine
from app.storage.database import (
    build_engine,
    build_session_factory,
    check_database_health,
    run_migrations,
)
from app.storage.repository import WorkspaceRepository
from app.tools.interface import MockToolsClientProtocol
from app.tools.mock_tools import MockToolsClient


@dataclass
class AppContainer:
    """Holds initialized runtime dependencies with strict grading/workspace decoupling."""

    settings: Settings
    logger: logging.Logger
    tools_client: MockToolsClientProtocol
    llm_adapter: LLMProviderProtocol | None
    engine: ServiceDeskEngine
    workspace_engine: Engine | None = None
    workspace_repo: WorkspaceRepository | None = None

    @classmethod
    def create(
        cls,
        settings: Settings | None = None,
        *,
        tools_client: MockToolsClientProtocol | None = None,
        llm_adapter: LLMProviderProtocol | None = None,
    ) -> "AppContainer":
        """Build container without forcing database or LLM keys unless configured."""
        cfg = settings or get_settings()
        secrets = [
            cfg.llm_api_key.get_secret_value(),
            cfg.database_url.get_secret_value(),
        ]
        logger = configure_logging(cfg.log_level, explicit_secrets=secrets)

        tools = tools_client or MockToolsClient(
            cfg.mock_tools_url,
            logger=logger,
        )
        llm: LLMProviderProtocol | None = llm_adapter
        if llm is None and cfg.is_llm_configured:
            llm = UnifiedLLMAdapter(cfg, logger=logger)

        desk_engine = ServiceDeskEngine(
            settings=cfg, tools=tools, llm=llm, logger=logger
        )

        db_engine: Engine | None = None
        repo: WorkspaceRepository | None = None
        if cfg.workspace_enabled:
            db_engine = build_engine(cfg.effective_database_url)
            run_migrations(db_engine)
            repo = WorkspaceRepository(build_session_factory(db_engine))
            logger.info(
                "Workspace persistence initialized",
                extra={"extra_data": {"database": cfg.safe_summary()["database_url"]}},
            )
        else:
            logger.info("Workspace persistence disabled (stateless grading mode)")

        return cls(
            settings=cfg,
            logger=logger,
            tools_client=tools,
            llm_adapter=llm,
            engine=desk_engine,
            workspace_engine=db_engine,
            workspace_repo=repo,
        )

    def check_workspace_ready(self) -> str:
        """Return 'disabled', 'ok', or raise on workspace DB check failure."""
        if not self.settings.workspace_enabled or self.workspace_engine is None:
            return "disabled"
        check_database_health(self.workspace_engine)
        return "ok"

    async def aclose(self) -> None:
        """Close async HTTP pools and optional SQLAlchemy connection pool cleanly."""
        for client in (self.tools_client, self.llm_adapter):
            aclose_fn = getattr(client, "aclose", None)
            if aclose_fn is not None:
                await aclose_fn()
        if self.workspace_engine is not None:
            self.workspace_engine.dispose()
