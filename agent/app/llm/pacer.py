"""Quota-aware provider request pacer, header parser, and daily exhaustion tracker."""

from __future__ import annotations

import asyncio
import re
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable

from app.deadline import DeadlineBudget
from app.exceptions import DailyQuotaExhaustedError, RateLimitError

DURATION_TOKEN_RE = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h)", re.IGNORECASE)

PROVIDER_DEFAULT_LIMITS: dict[str, tuple[int, int]] = {
    # Conservative default proactive RPM/TPM ceilings unless live headers report tighter/wider values.
    # Always verify actual account limits empirically (ADR-002).
    "gemini": (14, 240_000),
    "groq": (10, 7_500),
    "openrouter": (18, 120_000),
    "ollama": (120, 1_000_000),
}


def parse_reset_duration_s(raw: str | None) -> float | None:
    """Parse Retry-After seconds/HTTP-date or Go-style durations (e.g. '1m12.5s', '450ms')."""
    if not raw:
        return None
    val = raw.strip()
    if not val:
        return None
    try:
        secs = float(val)
        return max(0.0, secs)
    except ValueError:
        pass

    matches = DURATION_TOKEN_RE.findall(val)
    if matches and "".join(f"{n}{u}" for n, u in matches).lower() == val.lower():
        total = 0.0
        for num_str, unit in matches:
            num = float(num_str)
            u = unit.lower()
            if u == "ms":
                total += num / 1000.0
            elif u == "s":
                total += num
            elif u == "m":
                total += num * 60.0
            elif u == "h":
                total += num * 3600.0
        return max(0.0, total)

    try:
        dt = parsedate_to_datetime(val)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


@dataclass
class ProviderRatePacer:
    """Thread/task-safe async pacer tracking sliding-window RPM/TPM and daily exhaustion."""

    provider: str
    rpm_limit: int | None = None
    tpm_limit: int | None = None
    max_concurrency: int = 2
    daily_request_limit: int | None = None
    daily_token_limit: int | None = None
    clock: Callable[[], float] = time.monotonic
    sleep_fn: Callable[[float], Any] = asyncio.sleep

    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)
    _semaphore: asyncio.Semaphore = field(init=False)
    _req_timestamps: deque[float] = field(default_factory=deque, init=False)
    _token_events: deque[tuple[float, int]] = field(default_factory=deque, init=False)
    _blocked_until: float = field(default=0.0, init=False)
    _daily_exhausted: bool = field(default=False, init=False)
    _daily_requests_used: int = field(default=0, init=False)
    _daily_tokens_used: int = field(default=0, init=False)
    _last_observed_headers: dict[str, str] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        default_rpm, default_tpm = PROVIDER_DEFAULT_LIMITS.get(self.provider, (12, 50_000))
        if self.rpm_limit is None:
            self.rpm_limit = default_rpm
        if self.tpm_limit is None:
            self.tpm_limit = default_tpm
        self._semaphore = asyncio.Semaphore(max(1, self.max_concurrency))

    def _prune_windows(self, now: float) -> None:
        cutoff = now - 60.0
        while self._req_timestamps and self._req_timestamps[0] <= cutoff:
            self._req_timestamps.popleft()
        while self._token_events and self._token_events[0][0] <= cutoff:
            self._token_events.popleft()

    def mark_daily_exhausted(self) -> None:
        """Record hard daily quota exhaustion so retries abort immediately."""
        self._daily_exhausted = True

    def is_daily_exhausted(self) -> bool:
        """Return True if daily RPD/TPD limit is known to be exhausted."""
        if self._daily_exhausted:
            return True
        if self.daily_request_limit is not None and self._daily_requests_used >= self.daily_request_limit:
            return True
        if self.daily_token_limit is not None and self._daily_tokens_used >= self.daily_token_limit:
            return True
        return False

    async def acquire(
        self,
        *,
        estimated_tokens: int,
        budget: DeadlineBudget,
        mandatory: bool = False,
        operation_name: str = "llm_primary",
    ) -> None:
        """Wait smoothly for transient RPM/TPM clearance if budget admits the wait."""
        if self.is_daily_exhausted():
            raise DailyQuotaExhaustedError(
                f"{self.provider} daily quota exhausted; skipping request"
            )

        await self._semaphore.acquire()
        try:
            while True:
                async with self._lock:
                    if self.is_daily_exhausted():
                        raise DailyQuotaExhaustedError(
                            f"{self.provider} daily quota exhausted; skipping request"
                        )
                    now = self.clock()
                    self._prune_windows(now)

                    wait_s = 0.0
                    if self._blocked_until > now:
                        wait_s = max(wait_s, self._blocked_until - now)

                    if self.rpm_limit and len(self._req_timestamps) >= self.rpm_limit:
                        oldest_req = self._req_timestamps[0]
                        wait_s = max(wait_s, (oldest_req + 60.0) - now + 0.05)

                    cur_tokens = sum(tok for _, tok in self._token_events)
                    if (
                        self.tpm_limit
                        and estimated_tokens < self.tpm_limit
                        and cur_tokens + estimated_tokens > self.tpm_limit
                        and self._token_events
                    ):
                        oldest_tok_ts = self._token_events[0][0]
                        wait_s = max(wait_s, (oldest_tok_ts + 60.0) - now + 0.05)

                    if wait_s <= 0.0:
                        self._req_timestamps.append(now)
                        self._token_events.append((now, max(1, estimated_tokens)))
                        self._daily_requests_used += 1
                        return

                # Check deadline admission BEFORE sleeping
                if not budget.can_admit_retry(
                    wait_s + 3.0, mandatory=mandatory, operation_name=operation_name
                ):
                    raise RateLimitError(
                        f"Pacer wait ({wait_s:.2f}s) exceeds remaining deadline budget for {operation_name}",
                        retry_after_s=wait_s,
                    )
                await self.sleep_fn(wait_s)
        except Exception:
            self._semaphore.release()
            raise

    def release(self) -> None:
        """Release bounded concurrency slot after request finishes."""
        self._semaphore.release()

    def record_usage(self, *, actual_tokens: int) -> None:
        """Update daily token accumulator with measured provider usage."""
        self._daily_tokens_used += max(0, actual_tokens)

    def observe_rate_limit_headers(
        self, headers: dict[str, str], *, retry_after_s: float | None = None
    ) -> None:
        """Update backoff barrier and detect long daily resets from response headers."""
        lower_h = {k.lower(): v for k, v in headers.items()}
        self._last_observed_headers = lower_h
        now = self.clock()

        if retry_after_s is not None and retry_after_s > 0:
            self._blocked_until = max(self._blocked_until, now + retry_after_s)

        rem_req = lower_h.get("x-ratelimit-remaining-requests")
        reset_req = parse_reset_duration_s(lower_h.get("x-ratelimit-reset-requests"))
        if rem_req is not None and rem_req.strip() == "0" and reset_req is not None:
            if reset_req > 180.0:
                # Long reset (>3m) indicates daily/RPD exhaustion rather than RPM throttle
                self._daily_exhausted = True
            else:
                self._blocked_until = max(self._blocked_until, now + reset_req)

        rem_tok = lower_h.get("x-ratelimit-remaining-tokens")
        reset_tok = parse_reset_duration_s(lower_h.get("x-ratelimit-reset-tokens"))
        if rem_tok is not None and rem_tok.strip() == "0" and reset_tok is not None:
            if reset_tok > 180.0:
                self._daily_exhausted = True
            else:
                self._blocked_until = max(self._blocked_until, now + reset_tok)

    def snapshot(self) -> dict[str, object]:
        """Return safe diagnostics summary of pacer counters."""
        return {
            "provider": self.provider,
            "daily_requests_used": self._daily_requests_used,
            "daily_tokens_used": self._daily_tokens_used,
            "daily_exhausted": self.is_daily_exhausted(),
            "last_headers": dict(self._last_observed_headers),
        }
