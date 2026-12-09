"""Resilient HTTPX AsyncClient for the authoritative mock-tools service.

Enforces an explicit endpoint allowlist (zero /admin/* access), bypasses ambient
proxy variables for internal service discovery, enforces monotonic deadline-aware
retries with jittered backoff, and preserves deterministic Idempotency-Key headers.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import defaultdict
from typing import Any, Callable

import httpx

from app.deadline import DeadlineBudget
from app.exceptions import (
    DeadlineExceededError,
    MockToolsConflictError,
    MockToolsError,
    MockToolsUnavailableError,
)
from app.tools.interface import (
    CreateTicketPayload,
    CreateTicketResponse,
    CustomerMatchList,
    CustomerProfile,
    SlotAvailability,
    SlotCheckResult,
    ToolCallStats,
)

ALLOWED_TOOL_PATHS = frozenset({"/customer_lookup", "/slot_availability", "/create_ticket"})
RETRYABLE_STATUS_CODES = frozenset({502, 503, 504})


def make_ticket_idempotency_key(
    thread_id: str, *, session_scope: str | None = None
) -> str:
    """Build deterministic Idempotency-Key tied to thread (and demo session if scoped)."""
    clean_tid = thread_id.strip()
    if session_scope:
        clean_scope = session_scope.strip()
        return f"trackaroo-demo-{clean_scope}-{clean_tid}"
    return f"trackaroo-ticket-{clean_tid}"


class MockToolsClient:
    """Async HTTP client wrapping mock-tools with strict allowlist and 503 recovery."""

    def __init__(
        self,
        base_url: str,
        *,
        connect_timeout_s: float = 3.0,
        read_timeout_s: float = 8.0,
        base_backoff_s: float = 0.35,
        max_backoff_s: float = 3.5,
        max_attempts_read: int = 5,
        max_attempts_write: int = 7,
        transport: httpx.AsyncBaseTransport | None = None,
        rng: random.Random | None = None,
        sleep_fn: Callable[[float], Any] = asyncio.sleep,
        logger: logging.Logger | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._connect_timeout_s = connect_timeout_s
        self._read_timeout_s = read_timeout_s
        self._base_backoff_s = base_backoff_s
        self._max_backoff_s = max_backoff_s
        self._max_attempts_read = max_attempts_read
        self._max_attempts_write = max_attempts_write
        self._rng = rng or random.Random()
        self._sleep = sleep_fn
        self._logger = logger or logging.getLogger("trackaroo_agent.tools")
        self._ticket_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

        client_kwargs: dict[str, Any] = {
            "base_url": self._base_url,
            "trust_env": False,  # Never hijack internal/local MOCK_TOOLS_URL via HTTP_PROXY
            "limits": httpx.Limits(max_connections=20, max_keepalive_connections=10),
            "timeout": httpx.Timeout(read_timeout_s, connect=connect_timeout_s),
        }
        if transport is not None:
            client_kwargs["transport"] = transport
        self._client = httpx.AsyncClient(**client_kwargs)

    async def __aenter__(self) -> "MockToolsClient":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close underlying HTTPX connection pool cleanly."""
        await self._client.aclose()

    @staticmethod
    def _validate_path(path: str) -> str:
        if path not in ALLOWED_TOOL_PATHS:
            raise MockToolsError(
                f"Blocked disallowed mock-tools path {path!r}; only {sorted(ALLOWED_TOOL_PATHS)} permitted"
            )
        return path

    def _compute_backoff(self, attempt_index: int) -> float:
        raw = min(self._max_backoff_s, self._base_backoff_s * (2**attempt_index))
        return raw * (0.65 + 0.35 * self._rng.random())

    async def _request_with_retry(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        mandatory: bool,
        operation_name: str,
        max_attempts: int,
        budget: DeadlineBudget | None = None,
        stats: ToolCallStats | None = None,
    ) -> httpx.Response:
        self._validate_path(path)
        local_stats = stats if stats is not None else ToolCallStats()
        ambiguous_write = False
        last_exc: Exception | None = None

        for attempt in range(max_attempts):
            if budget is not None:
                try:
                    effective_read = budget.clamp_timeout(
                        self._read_timeout_s,
                        mandatory=mandatory,
                        operation_name=operation_name,
                    )
                except DeadlineExceededError as exc:
                    raise MockToolsUnavailableError(
                        f"Deadline exhausted before {operation_name} attempt {attempt + 1}"
                        + (" (ambiguous write state)" if ambiguous_write else "")
                    ) from exc
                req_timeout = httpx.Timeout(
                    effective_read,
                    connect=min(self._connect_timeout_s, effective_read),
                )
            else:
                req_timeout = httpx.Timeout(
                    self._read_timeout_s, connect=self._connect_timeout_s
                )

            t0 = time.perf_counter()
            local_stats.attempts += 1
            if attempt > 0:
                local_stats.retries += 1

            try:
                response = await self._client.request(
                    method,
                    path,
                    params=params,
                    json=json_body,
                    headers=headers,
                    timeout=req_timeout,
                )
                local_stats.tool_latency_ms += round((time.perf_counter() - t0) * 1000)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                local_stats.tool_latency_ms += round((time.perf_counter() - t0) * 1000)
                last_exc = exc
                if method == "POST":
                    ambiguous_write = True
                if attempt + 1 >= max_attempts:
                    break
                wait_s = self._compute_backoff(attempt)
                if budget is not None and not budget.can_admit_retry(
                    wait_s + 2.0, mandatory=mandatory, operation_name=operation_name
                ):
                    break
                await self._sleep(wait_s)
                continue

            if response.status_code in RETRYABLE_STATUS_CODES:
                if response.status_code == 503:
                    local_stats.http_503_count += 1
                if method == "POST":
                    ambiguous_write = True
                last_exc = MockToolsUnavailableError(
                    f"mock-tools returned HTTP {response.status_code} on {path}"
                )
                if attempt + 1 >= max_attempts:
                    break
                wait_s = self._compute_backoff(attempt)
                if budget is not None and not budget.can_admit_retry(
                    wait_s + 2.0, mandatory=mandatory, operation_name=operation_name
                ):
                    break
                await self._sleep(wait_s)
                continue

            return response

        suffix = " (outcome ambiguous after write failure)" if ambiguous_write else ""
        raise MockToolsUnavailableError(
            f"mock-tools {method} {path} failed after {local_stats.attempts} attempt(s){suffix}: {last_exc}"
        ) from last_exc

    async def lookup_by_phone(
        self,
        phone: str,
        *,
        budget: DeadlineBudget | None = None,
        stats: ToolCallStats | None = None,
    ) -> CustomerProfile | None:
        resp = await self._request_with_retry(
            "GET",
            "/customer_lookup",
            params={"phone": phone},
            mandatory=False,
            operation_name="customer_lookup",
            max_attempts=self._max_attempts_read,
            budget=budget,
            stats=stats,
        )
        if resp.status_code == 404:
            return None
        if resp.status_code == 400:
            raise MockToolsError(f"Bad customer_lookup phone request: {resp.text}")
        if resp.status_code != 200:
            raise MockToolsError(
                f"Unexpected customer_lookup status {resp.status_code}: {resp.text}"
            )
        return CustomerProfile.model_validate(resp.json())

    async def lookup_by_reg_number(
        self,
        reg_number: str,
        *,
        budget: DeadlineBudget | None = None,
        stats: ToolCallStats | None = None,
    ) -> CustomerProfile | None:
        resp = await self._request_with_retry(
            "GET",
            "/customer_lookup",
            params={"reg_number": reg_number},
            mandatory=False,
            operation_name="customer_lookup",
            max_attempts=self._max_attempts_read,
            budget=budget,
            stats=stats,
        )
        if resp.status_code == 404:
            return None
        if resp.status_code == 400:
            raise MockToolsError(f"Bad customer_lookup reg_number request: {resp.text}")
        if resp.status_code != 200:
            raise MockToolsError(
                f"Unexpected customer_lookup status {resp.status_code}: {resp.text}"
            )
        return CustomerProfile.model_validate(resp.json())

    async def lookup_by_name(
        self,
        name: str,
        *,
        budget: DeadlineBudget | None = None,
        stats: ToolCallStats | None = None,
    ) -> CustomerMatchList:
        resp = await self._request_with_retry(
            "GET",
            "/customer_lookup",
            params={"name": name},
            mandatory=False,
            operation_name="customer_lookup",
            max_attempts=self._max_attempts_read,
            budget=budget,
            stats=stats,
        )
        if resp.status_code == 404:
            return CustomerMatchList(matches=[])
        if resp.status_code == 400:
            raise MockToolsError(f"Bad customer_lookup name request: {resp.text}")
        if resp.status_code != 200:
            raise MockToolsError(
                f"Unexpected customer_lookup status {resp.status_code}: {resp.text}"
            )
        return CustomerMatchList.model_validate(resp.json())

    async def check_slot_availability(
        self,
        date: str,
        window: str | None = None,
        *,
        budget: DeadlineBudget | None = None,
        stats: ToolCallStats | None = None,
    ) -> SlotCheckResult:
        params: dict[str, str] = {"date": date}
        if window is not None:
            params["window"] = window
        resp = await self._request_with_retry(
            "GET",
            "/slot_availability",
            params=params,
            mandatory=False,
            operation_name="slot_availability",
            max_attempts=self._max_attempts_read,
            budget=budget,
            stats=stats,
        )
        if resp.status_code == 404:
            body = resp.json()
            return SlotCheckResult(slots=[], reason=body.get("reason", "not_found"))
        if resp.status_code == 400:
            raise MockToolsError(f"Bad slot_availability request: {resp.text}")
        if resp.status_code != 200:
            raise MockToolsError(
                f"Unexpected slot_availability status {resp.status_code}: {resp.text}"
            )
        data = resp.json()
        items = [data] if isinstance(data, dict) else data
        return SlotCheckResult(
            slots=[SlotAvailability.model_validate(s) for s in items],
            reason=None,
        )

    async def create_ticket(
        self,
        payload: CreateTicketPayload,
        *,
        idempotency_key: str,
        budget: DeadlineBudget | None = None,
        stats: ToolCallStats | None = None,
    ) -> CreateTicketResponse:
        if not idempotency_key.strip():
            raise MockToolsError("idempotency_key is mandatory for POST /create_ticket")
        lock = self._ticket_locks[idempotency_key]
        async with lock:
            resp = await self._request_with_retry(
                "POST",
                "/create_ticket",
                json_body=payload.model_dump(mode="python"),
                headers={"Idempotency-Key": idempotency_key},
                mandatory=True,
                operation_name="create_ticket",
                max_attempts=self._max_attempts_write,
                budget=budget,
                stats=stats,
            )
        if resp.status_code == 409:
            raise MockToolsConflictError(
                f"Slot {payload.slot_id} full during create_ticket (no ticket saved)"
            )
        if resp.status_code == 404:
            raise MockToolsError(f"Unknown slot {payload.slot_id}: {resp.text}")
        if resp.status_code != 200:
            raise MockToolsError(
                f"Unexpected create_ticket status {resp.status_code}: {resp.text}"
            )
        return CreateTicketResponse.model_validate(resp.json())
