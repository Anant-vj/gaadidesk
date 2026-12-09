"""Quota-aware provider request pacer, header parser, and daily exhaustion tracker."""

from __future__ import annotations

import asyncio
import re
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
from typing import Any, Callable, Literal

from app.deadline import DeadlineBudget
from app.exceptions import DailyQuotaExhaustedError, RateLimitError

DURATION_TOKEN_RE = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h)", re.IGNORECASE)
TRY_AGAIN_IN_RE = re.compile(r"try again in\s+((?:\d+(?:\.\d+)?(?:ms|[hms]))+)", re.IGNORECASE)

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


DAILY_QUOTA_TEXT_MARKERS = (
    "requests per day",
    "tokens per day",
    "daily limit",
    "per day",
    "(rpd)",
    "(tpd)",
    "free-models-per-day",
)


def inspect_quota_payload(
    body_text: str, *, status_code: int
) -> tuple[float | None, Literal["none", "temporary", "daily_confirmed"]]:
    """Extract server retry delay and separate temporary RPM/TPM limits from daily quotas."""
    retry_delay_s: float | None = None
    low = body_text.lower()
    if status_code != 429:
        return None, "none"

    try:
        parsed = json.loads(body_text)
    except (ValueError, TypeError):
        parsed = None

    if isinstance(parsed, dict):
        err = parsed.get("error")
        if isinstance(err, dict):
            msg = str(err.get("message") or "")
            m_retry = TRY_AGAIN_IN_RE.search(msg)
            if m_retry:
                d = parse_reset_duration_s(m_retry.group(1))
                if d is not None:
                    retry_delay_s = d
            details = err.get("details")
            has_per_day = False
            has_per_minute = False
            zero_quota = False
            if isinstance(details, list):
                for item in details:
                    if not isinstance(item, dict):
                        continue
                    t = str(item.get("@type", "")).lower()
                    if "retryinfo" in t:
                        delay = parse_reset_duration_s(str(item.get("retryDelay") or ""))
                        if delay is not None:
                            retry_delay_s = delay
                    elif "quotafailure" in t:
                        for v in item.get("violations") or []:
                            if not isinstance(v, dict):
                                continue
                            qid = str(v.get("quotaId", "")).lower()
                            qval = str(v.get("quotaValue", "")).strip()
                            if "perday" in qid or "daily" in qid:
                                has_per_day = True
                            if "perminute" in qid:
                                has_per_minute = True
                            if qval == "0":
                                zero_quota = True
            if has_per_day or zero_quota:
                return retry_delay_s, "daily_confirmed"
            if has_per_minute and not any(m in low for m in DAILY_QUOTA_TEXT_MARKERS):
                return retry_delay_s, "temporary"

    if retry_delay_s is None:
        m_body = TRY_AGAIN_IN_RE.search(body_text)
        if m_body:
            retry_delay_s = parse_reset_duration_s(m_body.group(1))

    if any(marker in low for marker in DAILY_QUOTA_TEXT_MARKERS):
        # Short leaky-bucket TPD/RPD delays (<=180s) recover dynamically without bricking the whole run
        if retry_delay_s is not None and retry_delay_s <= 180.0:
            return retry_delay_s, "temporary"
        return retry_delay_s, "daily_confirmed"
    return retry_delay_s, "temporary"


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
    _server_rem_tokens: int | None = field(default=None, init=False)
    _server_tokens_observed_at: float = field(default=0.0, init=False)
    _server_tokens_reset_at: float = field(default=0.0, init=False)
    _restriction_kind: Literal["none", "temporary", "unknown_restriction", "daily_confirmed"] = field(
        default="none", init=False
    )
    _daily_exhausted: bool = field(default=False, init=False)
    _daily_reset_at: float | None = field(default=None, init=False)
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

    def mark_daily_exhausted(self, *, reset_in_s: float | None = None) -> None:
        """Record confirmed daily quota exhaustion (clearing cleanly if reset time passes)."""
        self._daily_exhausted = True
        self._restriction_kind = "daily_confirmed"
        if reset_in_s is not None and reset_in_s > 0:
            self._daily_reset_at = self.clock() + reset_in_s

    def is_daily_exhausted(self) -> bool:
        """Return True only when daily quota exhaustion is confirmed and still active."""
        now = self.clock()
        if self._daily_exhausted:
            if self._daily_reset_at is not None and now >= self._daily_reset_at:
                self._daily_exhausted = False
                self._daily_reset_at = None
                self._restriction_kind = "none"
            else:
                return True
        if self.daily_request_limit is not None and self._daily_requests_used >= self.daily_request_limit:
            return True
        if self.daily_token_limit is not None and self._daily_tokens_used >= self.daily_token_limit:
            return True
        return False

    @property
    def restriction_kind(self) -> str:
        """Expose latest restriction classification ('none', 'temporary', 'unknown_restriction', 'daily_confirmed')."""
        return self._restriction_kind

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
        no_progress_sleeps = 0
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

                    if (
                        self._server_rem_tokens is not None
                        and self.tpm_limit
                        and self.tpm_limit > 0
                    ):
                        # Continuous leaky-bucket refill model calibrated from provider rate-limit headers
                        rate_per_s = self.tpm_limit / 60.0
                        elapsed_since_obs = max(0.0, now - self._server_tokens_observed_at)
                        projected_rem = min(
                            float(self.tpm_limit),
                            float(self._server_rem_tokens) + elapsed_since_obs * rate_per_s,
                        )
                        if float(estimated_tokens) > projected_rem and rate_per_s > 0:
                            deficit = float(estimated_tokens) - projected_rem
                            need_s = (deficit / rate_per_s) + 0.75
                            wait_s = max(wait_s, need_s)
                    else:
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
                        if self._server_rem_tokens is not None and self.tpm_limit:
                            rate_per_s = self.tpm_limit / 60.0
                            elapsed_since_obs = max(0.0, now - self._server_tokens_observed_at)
                            projected_rem = min(
                                float(self.tpm_limit),
                                float(self._server_rem_tokens) + elapsed_since_obs * rate_per_s,
                            )
                            self._server_rem_tokens = max(0, int(projected_rem - estimated_tokens))
                            self._server_tokens_observed_at = now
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
                before_sleep = self.clock()
                await self.sleep_fn(wait_s)
                after_sleep = self.clock()
                if wait_s >= 0.05 and (after_sleep - before_sleep) < min(0.01, wait_s * 0.1):
                    no_progress_sleeps += 1
                    if no_progress_sleeps >= 3:
                        raise RateLimitError(
                            f"{self.provider} pacer clock did not advance across {no_progress_sleeps} sleeps",
                            retry_after_s=wait_s,
                        )
                else:
                    no_progress_sleeps = 0
        except Exception:
            self._semaphore.release()
            raise

    def release(self) -> None:
        """Release bounded concurrency slot after request finishes."""
        self._semaphore.release()

    def record_usage(self, *, actual_tokens: int, reserved_estimate: int = 0) -> None:
        """Update daily token accumulator and reconcile sliding-window TPM estimate with actual usage."""
        clean_actual = max(0, actual_tokens)
        self._daily_tokens_used += clean_actual
        if clean_actual > reserved_estimate:
            self._token_events.append((self.clock(), clean_actual - reserved_estimate))
        elif reserved_estimate > clean_actual and self._token_events:
            # Replace over-estimated reservation with actual token consumption
            for idx in range(len(self._token_events) - 1, -1, -1):
                ts, val = self._token_events[idx]
                if val == reserved_estimate:
                    self._token_events[idx] = (ts, clean_actual)
                    return
            over_reserved = reserved_estimate - clean_actual
            for idx in range(len(self._token_events) - 1, -1, -1):
                if over_reserved <= 0:
                    break
                ts, val = self._token_events[idx]
                trim = min(val, over_reserved)
                self._token_events[idx] = (ts, val - trim)
                over_reserved -= trim

    def observe_rate_limit_headers(
        self,
        headers: dict[str, str],
        *,
        retry_after_s: float | None = None,
        status_code: int = 200,
        body_text: str = "",
    ) -> str:
        """Classify and record throttling vs unknown restrictions vs confirmed daily quotas.

        Never marks daily exhaustion solely from a >180s reset header without documented
        daily semantics or explicit daily quota evidence.
        """
        lower_h = {k.lower(): v for k, v in headers.items()}
        self._last_observed_headers = lower_h
        now = self.clock()
        kind: Literal["none", "temporary", "unknown_restriction", "daily_confirmed"] = "none"

        # 1. Inspect structured provider error details (especially Gemini QuotaFailure / RetryInfo)
        gemini_retry_s, gemini_scope = inspect_quota_payload(body_text, status_code=status_code)
        effective_retry = retry_after_s if retry_after_s is not None else gemini_retry_s
        if gemini_scope == "daily_confirmed":
            self.mark_daily_exhausted(reset_in_s=effective_retry)
            return "daily_confirmed"

        if effective_retry is not None and effective_retry > 0:
            self._blocked_until = max(self._blocked_until, now + effective_retry)
            kind = "unknown_restriction" if effective_retry > 180.0 and gemini_scope != "temporary" else "temporary"

        # 2. Check provider-specific headers honestly
        rem_req = lower_h.get("x-ratelimit-remaining-requests")
        reset_req = parse_reset_duration_s(lower_h.get("x-ratelimit-reset-requests"))
        if rem_req is not None and rem_req.strip() == "0" and reset_req is not None:
            # Groq documents x-ratelimit-limit-requests / remaining-requests as RPD;
            # on HTTP 429 or very long daily resets (>=12h), classify as confirmed daily exhaustion
            is_groq_daily = self.provider == "groq" and (
                reset_req >= 43_200.0 or (status_code == 429 and "rpd" in body_text.lower())
            )
            if is_groq_daily:
                self.mark_daily_exhausted(reset_in_s=reset_req)
                return "daily_confirmed"
            self._blocked_until = max(self._blocked_until, now + reset_req)
            kind = "unknown_restriction" if reset_req > 180.0 else "temporary"

        lim_tok = lower_h.get("x-ratelimit-limit-tokens")
        if lim_tok is not None:
            try:
                parsed_lim = int(float(lim_tok.strip()))
                if parsed_lim > 0:
                    self.tpm_limit = parsed_lim
            except ValueError:
                pass

        rem_tok = lower_h.get("x-ratelimit-remaining-tokens")
        reset_tok = parse_reset_duration_s(lower_h.get("x-ratelimit-reset-tokens"))
        if rem_tok is not None and reset_tok is not None:
            try:
                rem_tok_val = int(float(rem_tok.strip()))
                self._server_rem_tokens = max(0, rem_tok_val)
                self._server_tokens_observed_at = now
                self._server_tokens_reset_at = now + reset_tok
            except ValueError:
                rem_tok_val = None
            if rem_tok.strip() == "0":
                # Token windows on Groq/OpenAI-compatible providers are normally TPM cooldowns, not daily locks
                self._blocked_until = max(self._blocked_until, now + reset_tok)
                if reset_tok > 180.0:
                    kind = "unknown_restriction"
                elif kind == "none":
                    kind = "temporary"

        if kind != "none":
            self._restriction_kind = kind
        return self._restriction_kind

    def snapshot(self) -> dict[str, object]:
        """Return safe diagnostics summary of pacer counters."""
        return {
            "provider": self.provider,
            "restriction_kind": self._restriction_kind,
            "daily_requests_used": self._daily_requests_used,
            "daily_tokens_used": self._daily_tokens_used,
            "daily_exhausted": self.is_daily_exhausted(),
            "last_headers": dict(self._last_observed_headers),
        }
