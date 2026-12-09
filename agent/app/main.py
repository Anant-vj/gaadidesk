"""FastAPI application entry point for Trackaroo Service Desk Agent."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.deps import AppContainer
from app.llm.interface import LLMProviderProtocol
from app.schemas.official import ThreadInput, TicketOutput
from app.tools.interface import MockToolsClientProtocol


def get_container(request: Request) -> AppContainer:
    """Retrieve initialized AppContainer from FastAPI app state."""
    return request.app.state.container


def create_app(
    settings: Settings | None = None,
    *,
    tools_client: MockToolsClientProtocol | None = None,
    llm_adapter: LLMProviderProtocol | None = None,
) -> FastAPI:
    """Create configured FastAPI app instance supporting isolated testing."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        container = AppContainer.create(
            settings, tools_client=tools_client, llm_adapter=llm_adapter
        )
        application.state.container = container
        try:
            yield
        finally:
            await container.aclose()

    application = FastAPI(
        title="Trackaroo Dealership Service Desk Agent",
        version="0.2.0-m2",
        lifespan=lifespan,
    )

    effective_settings = settings if settings is not None else get_settings()
    if effective_settings.demo_mode:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=effective_settings.allowed_origins_list,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Content-Type", "X-Demo-Session-Id"],
        )

    @application.get("/health")
    async def health() -> dict[str, object]:
        """Liveness probe verifying process responsiveness."""
        return {
            "status": "ok",
            "service": "trackaroo-service-desk-agent",
            "milestone": "m2-deterministic-engine",
            "engine_ready": True,
        }

    @application.get("/ready")
    async def ready(container: AppContainer = Depends(get_container)) -> JSONResponse:
        """Readiness probe validating config and optional workspace DB connectivity."""
        try:
            workspace_db_status = container.check_workspace_ready()
        except Exception as exc:  # pragma: no cover - defensive readiness fallback
            container.logger.error(
                "Workspace readiness probe failed",
                extra={"extra_data": {"error": str(exc)}},
            )
            return JSONResponse(
                status_code=503,
                content={
                    "status": "not_ready",
                    "workspace_db": "error",
                    "config": container.settings.safe_summary(),
                },
            )

        return JSONResponse(
            status_code=200,
            content={
                "status": "ready",
                "workspace_db": workspace_db_status,
                "engine_ready": True,
                "config": container.settings.safe_summary(),
            },
        )

    @application.post("/process", response_model=TicketOutput)
    async def process_thread(
        payload: ThreadInput,
        container: AppContainer = Depends(get_container),
    ) -> TicketOutput:
        """Execute shared service-desk engine and return strict official TicketOutput only."""
        result = await container.engine.process_thread(payload)
        container.logger.info(
            "Processed conversation thread",
            extra={
                "extra_data": {
                    "thread_id": payload.thread_id,
                    "intent": result.ticket.intent,
                    "booking_status": result.ticket.booking.status,
                    "needs_human": result.ticket.needs_human,
                    "execution_outcome": result.advisor_meta.telemetry.execution_outcome,
                }
            },
        )
        return result.ticket

    return application


app = create_app()
