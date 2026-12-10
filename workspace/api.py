"""Broker-authenticated, anonymous GaadiDesk workspace. The grading app never mounts this."""

import asyncio
from contextlib import asynccontextmanager, suppress
import hashlib
import hmac
import logging
import re
from typing import Annotated

from fastapi import FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy.exc import OperationalError

from app.config import Settings
from app.llm.adapter import UnifiedLLMAdapter
from app.pipeline.engine import ServiceDeskEngine
from app.schemas.official import ThreadInput

from .config import DemoConfig
from .contracts import (
    Action, ActionView, Conversation, Filter, JobView, LiveExample, NewConversation, QueueView,
    ResetSession, SessionView, StartSession,
)
from .store import WorkspaceError, WorkspaceStore
from .tools import ScopedTools

PREFIX = "/api/workspace/v1"
COOKIE = "gaadidesk_session"
COOKIE_FORMAT = re.compile(r"([a-f0-9-]{36})\.([a-f0-9]{64})\Z")
IDEMPOTENCY = Annotated[str, Header(min_length=12, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")]
MAX_BODY = 12 * 1024
logger = logging.getLogger("gaadidesk.workspace")


def _digest(secret: bytes, purpose: str, value: str) -> str:
    return hmac.new(secret, f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()


def _cookie_scope(request: Request, secret: bytes) -> str | None:
    cookie = request.cookies.get(COOKIE, "")
    match = COOKIE_FORMAT.fullmatch(cookie)
    if not match:
        return None
    scope, signature = match.groups()
    return scope if hmac.compare_digest(signature, _digest(secret, "session", scope)) else None


class WorkspaceService:
    def __init__(self, config: DemoConfig, *, provider_transport=None):
        self.store = WorkspaceStore(config)
        self.settings = Settings(
            LLM_PROVIDER="gemini", LLM_MODEL="gemini-3.5-flash-lite", LLM_STRONG_MODEL="",
            LLM_API_KEY=config.gemini_key.get_secret_value(), ENABLE_SECONDARY_VERIFICATION=True,
            WORKSPACE_ENABLED=False, DATABASE_URL="", DEMO_MODE=False,
        )
        self.adapter = UnifiedLLMAdapter(self.settings, transport=provider_transport) if config.live else None
        self.wake = asyncio.Event()

    async def process_next(self) -> bool:
        work = self.store.claim()
        if not work:
            return False
        result = None
        if self.adapter is not None and not self.adapter.pacer.is_daily_exhausted():
            tools = ScopedTools(self.store, work.scope, work.generation, work.job_id)
            engine = ServiceDeskEngine(self.settings, tools, llm=self.adapter)
            try:
                result = await engine.process_thread(ThreadInput.model_validate(work.thread), session_scope=work.scope)
            except Exception:
                # Synthetic input and HTTP credentials are intentionally omitted from logs.
                logger.error("GaadiDesk job left an uncertain outcome. job=%s", work.job_id)
        self.store.finish(work, result)
        return True

    async def worker(self):
        while True:
            await self.wake.wait()
            self.wake.clear()
            while True:
                try:
                    if not await self.process_next():
                        break
                except OperationalError:
                    logger.warning("GaadiDesk storage temporarily unavailable")
                    await asyncio.sleep(2)


def create_app(config: DemoConfig | None = None, *, provider_transport=None, workers=True) -> FastAPI:
    settings = config or DemoConfig()
    secret = settings.broker_secret.get_secret_value().encode()
    service = None

    @asynccontextmanager
    async def lifespan(application):
        if len(secret) < 32:
            raise RuntimeError("GAADIDESK_BROKER_SECRET must have at least 32 bytes")
        application.state.service = workspace()
        service = application.state.service
        service.store.migrate()
        service.wake.set()
        tasks = [asyncio.create_task(service.worker()) for _ in range(2)] if workers and settings.live else []
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with suppress(asyncio.CancelledError):
                    await task
            if service.adapter:
                await service.adapter.aclose()
            service.store.engine.dispose()

    def workspace():
        nonlocal service
        if service is None:
            service = WorkspaceService(settings, provider_transport=provider_transport)
        return service

    app = FastAPI(
        title="GaadiDesk workspace companion", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
    )

    @app.middleware("http")
    async def broker(request: Request, call_next):
        if request.url.path.startswith(PREFIX):
            supplied = request.headers.get("x-gaadidesk-broker", "").encode()
            if len(secret) < 32 or not hmac.compare_digest(secret, supplied):
                return JSONResponse({"code": "NOT_FOUND", "message": "This route is unavailable."}, status_code=404)
            if request.method in {"POST", "PATCH"}:
                length = request.headers.get("content-length", "")
                if not re.fullmatch(r"[0-9]{1,5}", length) or int(length) > MAX_BODY:
                    return JSONResponse({"code": "INPUT_LIMIT", "message": "Use a smaller demo request."}, status_code=413)
                if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
                    return JSONResponse({"code": "INVALID_INPUT", "message": "Use a JSON request."}, status_code=415)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(WorkspaceError)
    async def business_error(_, error):
        data = {"code": error.code, "message": error.message}
        if error.revision is not None:
            data["revision"] = error.revision
        headers = {"Retry-After": "60"} if error.status == 429 else None
        return JSONResponse(data, status_code=error.status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_, error):
        return JSONResponse(
            {"code": "INVALID_INPUT", "message": "Check the demo request fields."}, status_code=422,
        )

    @app.exception_handler(OperationalError)
    async def storage_unavailable(_, error):
        return JSONResponse(
            {"code": "RETRY_LATER", "message": "The demo desk storage is temporarily unavailable."}, status_code=503,
        )

    def scope(request: Request):
        return _cookie_scope(request, secret)

    def visitor(request: Request):
        # The same-origin proxy supplies this value. The browser cannot set it on the internal request.
        value = request.headers.get("x-gaadidesk-visitor", "default")[:128]
        return _digest(secret, "visitor", value)

    def availability(view):
        adapter = workspace().adapter
        if adapter and adapter.pacer.is_daily_exhausted():
            view.live_enabled = False
        return view

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "gaadidesk-workspace"}

    @app.post(PREFIX + "/session", response_model=SessionView, status_code=201)
    def start(body: StartSession, request: Request, response: Response):
        session_id, view, created = workspace().store.start(scope(request), visitor(request))
        if not created:
            response.status_code = 200
        response.set_cookie(
            COOKIE, f"{session_id}.{_digest(secret, 'session', session_id)}", httponly=True,
            secure=settings.secure_cookie, samesite="lax", max_age=7200, path="/",
        )
        return availability(view)

    @app.get(PREFIX + "/session", response_model=SessionView)
    def session(request: Request):
        return availability(workspace().store.session(scope(request)))

    @app.post(PREFIX + "/session/reset", response_model=SessionView)
    def reset(body: ResetSession, request: Request, idempotency_key: IDEMPOTENCY):
        return availability(workspace().store.reset(scope(request), body.revision, idempotency_key))

    @app.get(PREFIX + "/conversations", response_model=QueueView)
    def queue(request: Request, filter: Filter = "all", q: Annotated[str, Query(max_length=100)] = "",
              cursor: Annotated[str | None, Query(max_length=64)] = None,
              limit: Annotated[int, Query(ge=1, le=40)] = 20):
        return workspace().store.queue(scope(request), filter, q, cursor, limit)

    @app.post(PREFIX + "/conversations", response_model=JobView, status_code=202)
    async def submit(body: NewConversation, request: Request, idempotency_key: IDEMPOTENCY):
        if isinstance(body, LiveExample) and workspace().adapter and workspace().adapter.pacer.is_daily_exhausted():
            raise WorkspaceError(429, "DEMO_LIMIT", "Live demo allowance is used. Try a saved example.")
        service = workspace()
        job = service.store.submit(scope(request), visitor(request), body, idempotency_key)
        if job.status == "queued":
            service.wake.set()
        return job

    @app.get(PREFIX + "/jobs/{job_id}", response_model=JobView)
    def read_job(job_id: str, request: Request, response: Response):
        job = workspace().store.read_job(scope(request), job_id)
        if job.status in ("queued", "running"):
            response.headers["Retry-After"] = "2"
        return job

    @app.get(PREFIX + "/conversations/{conversation_id}", response_model=Conversation)
    def detail(conversation_id: str, request: Request):
        return workspace().store.detail(scope(request), conversation_id)

    @app.patch(PREFIX + "/conversations/{conversation_id}/actions", response_model=ActionView)
    def update(conversation_id: str, action: Action, request: Request, if_match: Annotated[str, Header()]):
        match = re.fullmatch(r'"?([0-9]{1,10})"?', if_match)
        if not match:
            raise WorkspaceError(422, "INVALID_REVISION", "Refresh before saving.")
        return workspace().store.update(scope(request), conversation_id, int(match.group(1)), action)

    @app.get(PREFIX + "/conversations/{conversation_id}/handoff.txt", response_class=PlainTextResponse)
    def export(conversation_id: str, request: Request):
        data = workspace().store.detail(scope(request), conversation_id)
        lines = ["GaadiDesk · Synthetic workspace handover",
                 f"Source: {'saved example' if data.row.source == 'saved_example' else 'live demo'}",
                 f"Customer: {data.row.customer_display or 'Unavailable'}",
                 f"Vehicle: {data.row.vehicle_display or 'Unavailable'}"]
        if data.result:
            ticket = data.result.ticket
            lines += [f"Next step: {data.result.advisor.next_step_label}",
                      f"Booking: {ticket.booking.status.replace('_', ' ')}"]
            if ticket.booking.status == "booked" and ticket.booking.ticket_id:
                lines.append(f"Reference: {ticket.booking.ticket_id}")
            lines.extend(f"Customer words: {e.quote}" for e in data.result.evidence if e.source == "customer_quote")
        lines += [f"Assigned to: {data.actions.assigned_to or 'Unassigned'}", f"Note: {data.actions.handover_note}"]
        return PlainTextResponse("\n".join(lines) + "\n", headers={
            "Content-Disposition": 'attachment; filename="gaadidesk-handover.txt"',
        })

    return app


app = create_app()
