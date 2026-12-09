"""FastAPI application entry point for Trackaroo Service Desk Agent."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.deps import AppContainer
from app.exceptions import EngineNotImplementedError
from app.schemas.official import ThreadInput


def get_container(request: Request) -> AppContainer:
    """Retrieve initialized AppContainer from FastAPI app state."""
    return request.app.state.container


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create configured FastAPI app instance supporting isolated testing."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        container = AppContainer.create(settings)
        application.state.container = container
        try:
            yield
        finally:
            container.close()

    application = FastAPI(
        title="Trackaroo Dealership Service Desk Agent",
        version="0.1.0-m1",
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

    @application.exception_handler(EngineNotImplementedError)
    async def _handle_not_implemented(
        _request: Request, exc: EngineNotImplementedError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=501,
            content={"error": "not_implemented", "detail": str(exc)},
        )

    @application.get("/health")
    async def health() -> dict[str, object]:
        """Liveness probe verifying process responsiveness."""
        return {
            "status": "ok",
            "service": "trackaroo-service-desk-agent",
            "milestone": "m1-foundation",
            "engine_ready": False,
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
                "engine_ready": False,
                "config": container.settings.safe_summary(),
            },
        )

    @application.post("/process")
    async def process_thread(
        payload: ThreadInput,
        container: AppContainer = Depends(get_container),
    ) -> JSONResponse:
        """Validate official thread contract strictly; refuse fake output until Milestone 2."""
        container.logger.info(
            "Validated official ThreadInput payload",
            extra={
                "extra_data": {
                    "thread_id": payload.thread_id,
                    "message_count": len(payload.messages),
                }
            },
        )
        raise EngineNotImplementedError(
            "Core processing engine is scheduled for Milestone 2; "
            f"thread {payload.thread_id} passed strict schema validation only."
        )

    return application


app = create_app()
