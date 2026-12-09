"""Unified async LLM provider adapter supporting Gemini, Groq, OpenRouter, and Ollama."""

from __future__ import annotations

import json
import logging
import random
import time
from typing import Any

import httpx
from pydantic import ValidationError

from app.config import Settings
from app.deadline import DeadlineBudget
from app.exceptions import (
    ConfigurationError,
    DailyQuotaExhaustedError,
    DeadlineExceededError,
    InvalidStructuredOutputError,
    LLMProviderError,
    RateLimitError,
    UnsupportedStructuredOutputError,
)
from app.llm.interface import LLMCallLedger, LLMRequest, LLMResponse, LLMUsage
from app.llm.pacer import ProviderRatePacer, inspect_quota_payload, parse_reset_duration_s
from app.llm.schema import LLMSemanticExtraction


def _estimate_prompt_tokens(request: LLMRequest) -> int:
    # Balanced pre-flight estimate covering prompt + typical structured completion
    char_len = len(request.system_prompt) + len(request.user_prompt)
    return max(500, (char_len // 3) + 450)


def _looks_like_daily_quota_error(status_code: int, body_text: str) -> bool:
    _, scope = inspect_quota_payload(body_text, status_code=status_code)
    return scope == "daily_confirmed"


def _looks_like_schema_unsupported(status_code: int, body_text: str) -> bool:
    if status_code != 400:
        return False
    low = body_text.lower()
    return any(
        k in low
        for k in (
            "response_format",
            "json_schema",
            "responsejsonschema",
            "structured output",
            "not supported",
        )
    )


class UnifiedLLMAdapter:
    """Model-independent async REST adapter adhering strictly to official provider APIs."""

    def __init__(
        self,
        settings: Settings,
        *,
        pacer: ProviderRatePacer | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        connect_timeout_s: float = 5.0,
        read_timeout_s: float = 25.0,
        max_retries: int = 3,
        rng: random.Random | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._settings = settings
        self._pacer = pacer or ProviderRatePacer(provider=settings.llm_provider)
        self._connect_timeout_s = connect_timeout_s
        self._read_timeout_s = read_timeout_s
        self._max_retries = max_retries
        self._rng = rng or random.Random()
        self._logger = logger or logging.getLogger("trackaroo_agent.llm")

        # External cloud providers honor host proxy env vars (trust_env=True);
        # local Ollama avoids proxy hijacking (trust_env=False).
        use_trust_env = settings.llm_provider != "ollama"
        client_kwargs: dict[str, Any] = {
            "trust_env": use_trust_env,
            "limits": httpx.Limits(max_connections=10, max_keepalive_connections=5),
            "timeout": httpx.Timeout(read_timeout_s, connect=connect_timeout_s),
        }
        if transport is not None:
            client_kwargs["transport"] = transport
        self._client = httpx.AsyncClient(**client_kwargs)

    @property
    def pacer(self) -> ProviderRatePacer:
        """Expose pacer for telemetry and concurrent test inspection."""
        return self._pacer

    async def aclose(self) -> None:
        """Release HTTPX connection pool."""
        await self._client.aclose()

    def _build_http_call(
        self, request: LLMRequest, model_name: str
    ) -> tuple[str, dict[str, str], dict[str, Any]]:
        provider = self._settings.llm_provider
        api_key = self._settings.llm_api_key.get_secret_value().strip()

        if provider != "ollama" and not api_key:
            raise ConfigurationError(f"LLM_API_KEY is missing for provider {provider}")

        if provider == "gemini":
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model_name}:generateContent"
            )
            headers = {
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            }
            gen_cfg: dict[str, Any] = {
                "temperature": request.temperature,
                "maxOutputTokens": request.max_output_tokens,
                "responseMimeType": "application/json",
                "responseJsonSchema": request.json_schema,
            }
            # Bound reasoning tokens cleanly across Gemini 2.5 vs 3.x models
            if "2.5" in model_name and "flash" in model_name:
                gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
            elif model_name.startswith("gemini-3"):
                gen_cfg["thinkingConfig"] = {"thinkingLevel": "low"}
            body = {
                "systemInstruction": {"parts": [{"text": request.system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": request.user_prompt}]}],
                "generationConfig": gen_cfg,
            }
            return url, headers, body

        if provider == "groq":
            url = "https://api.groq.com/openai/v1/chat/completions"
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            }
            body = {
                "model": model_name,
                "temperature": request.temperature,
                "max_tokens": request.max_output_tokens,
                "messages": [
                    {"role": "system", "content": request.system_prompt},
                    {"role": "user", "content": request.user_prompt},
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": request.schema_name,
                        "strict": True,
                        "schema": request.json_schema,
                    },
                },
            }
            if "gpt-oss" in model_name:
                body["reasoning_effort"] = "medium" if request.model_override else "low"
                body["reasoning_format"] = "parsed"
            elif "qwen" in model_name:
                # Default Pass 1 to none and cap max_tokens under Groq 1,000 OTPM pre-check ceiling
                body["reasoning_effort"] = "low" if request.model_override else "none"
                body["max_tokens"] = min(request.max_output_tokens, 800 if request.model_override else 650)
                if request.model_override:
                    body["reasoning_format"] = "parsed"
            return url, headers, body

        if provider == "openrouter":
            url = "https://openrouter.ai/api/v1/chat/completions"
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
                "X-Title": "Trackaroo-Service-Desk-Agent",
            }
            body = {
                "model": model_name,
                "temperature": request.temperature,
                "max_tokens": request.max_output_tokens,
                "messages": [
                    {"role": "system", "content": request.system_prompt},
                    {"role": "user", "content": request.user_prompt},
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": request.schema_name,
                        "strict": True,
                        "schema": request.json_schema,
                    },
                },
            }
            return url, headers, body

        if provider == "ollama":
            url = f"{self._settings.ollama_host}/api/chat"
            headers = {"Content-Type": "application/json"}
            body = {
                "model": model_name,
                "stream": False,
                "format": request.json_schema,
                "options": {
                    "temperature": request.temperature,
                    "num_predict": request.max_output_tokens,
                },
                "messages": [
                    {"role": "system", "content": request.system_prompt},
                    {"role": "user", "content": request.user_prompt},
                ],
            }
            return url, headers, body

        raise ConfigurationError(f"Unsupported LLM_PROVIDER: {provider}")

    def _parse_provider_response(
        self, data: dict[str, Any], model_name: str, latency_ms: int, headers: dict[str, str]
    ) -> LLMResponse:
        provider = self._settings.llm_provider
        raw_text = ""
        usage: LLMUsage

        if provider == "gemini":
            candidates = data.get("candidates") or []
            if not candidates:
                raise InvalidStructuredOutputError("Gemini response contained zero candidates")
            parts = (candidates[0].get("content") or {}).get("parts") or []
            raw_text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))
            meta = data.get("usageMetadata")
            if isinstance(meta, dict) and (
                "promptTokenCount" in meta or "candidatesTokenCount" in meta
            ):
                p_tok = int(meta.get("promptTokenCount") or 0)
                c_tok = int(meta.get("candidatesTokenCount") or 0)
                r_tok = meta.get("thoughtsTokenCount")
                r_int = int(r_tok) if r_tok is not None else None
                cached = meta.get("cachedContentTokenCount")
                usage = LLMUsage(
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok + (r_int or 0),
                    reasoning_tokens=r_int,
                    cached_tokens=int(cached) if cached is not None else None,
                    tokens_estimated=False,
                )
            else:
                usage = LLMUsage(prompt_tokens=0, completion_tokens=0, tokens_estimated=True)

        elif provider in ("groq", "openrouter"):
            choices = data.get("choices") or []
            if not choices:
                raise InvalidStructuredOutputError(f"{provider} response contained zero choices")
            msg = choices[0].get("message") or {}
            raw_text = str(msg.get("content") or "")
            u = data.get("usage")
            if isinstance(u, dict) and ("prompt_tokens" in u or "completion_tokens" in u):
                p_det = u.get("prompt_tokens_details") or {}
                c_det = u.get("completion_tokens_details") or {}
                r_tok = c_det.get("reasoning_tokens")
                cached = p_det.get("cached_tokens")
                usage = LLMUsage(
                    prompt_tokens=int(u.get("prompt_tokens") or 0),
                    completion_tokens=int(u.get("completion_tokens") or 0),
                    reasoning_tokens=int(r_tok) if r_tok is not None else None,
                    cached_tokens=int(cached) if cached is not None else None,
                    tokens_estimated=False,
                )
            else:
                usage = LLMUsage(prompt_tokens=0, completion_tokens=0, tokens_estimated=True)

        elif provider == "ollama":
            msg = data.get("message") or {}
            raw_text = str(msg.get("content") or "")
            if "prompt_eval_count" in data or "eval_count" in data:
                usage = LLMUsage(
                    prompt_tokens=int(data.get("prompt_eval_count") or 0),
                    completion_tokens=int(data.get("eval_count") or 0),
                    tokens_estimated=False,
                )
            else:
                usage = LLMUsage(prompt_tokens=0, completion_tokens=0, tokens_estimated=True)
        else:
            raise ConfigurationError(f"Unsupported provider: {provider}")

        try:
            parsed_dict = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise InvalidStructuredOutputError(
                f"{provider} returned non-JSON structured output: {exc}"
            ) from exc

        try:
            LLMSemanticExtraction.model_validate(parsed_dict)
        except ValidationError as exc:
            raise InvalidStructuredOutputError(
                f"{provider} JSON failed LLMSemanticExtraction validation: {exc}"
            ) from exc

        return LLMResponse(
            provider=provider,
            model=model_name,
            raw_text=raw_text,
            parsed_json=parsed_dict,
            usage=usage,
            latency_ms=latency_ms,
            rate_limit_headers=headers,
        )

    async def generate_structured_with_telemetry(
        self,
        request: LLMRequest,
        *,
        budget: DeadlineBudget,
        mandatory: bool = False,
        operation_name: str = "llm_primary",
        ledger: LLMCallLedger | None = None,
    ) -> tuple[LLMResponse, int, int]:
        """Execute structured completion with quota-aware retries and honest ledger accounting."""
        model_name = request.model_override or self._settings.llm_model
        url, headers, body = self._build_http_call(request, model_name)
        est_tokens = _estimate_prompt_tokens(request)
        active_ledger = ledger if ledger is not None else LLMCallLedger()
        calls_made = 0
        retries = 0
        last_exc: Exception | None = None

        for attempt in range(self._max_retries + 1):
            await self._pacer.acquire(
                estimated_tokens=est_tokens,
                budget=budget,
                mandatory=mandatory,
                operation_name=operation_name,
            )
            calls_made += 1
            active_ledger.llm_calls += 1
            if attempt > 0:
                retries += 1
                active_ledger.retries += 1

            t0 = time.perf_counter()
            released = False
            try:
                eff_read = budget.clamp_timeout(
                    self._read_timeout_s,
                    mandatory=mandatory,
                    operation_name=operation_name,
                )
                resp = await self._client.post(
                    url,
                    headers=headers,
                    json=body,
                    timeout=httpx.Timeout(
                        eff_read, connect=min(self._connect_timeout_s, eff_read)
                    ),
                )
                latency_ms = round((time.perf_counter() - t0) * 1000)
            except DeadlineExceededError:
                active_ledger.provider_errors += 1
                active_ledger.record_missing_usage_failure()
                raise
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                active_ledger.provider_errors += 1
                active_ledger.record_missing_usage_failure()
                last_exc = LLMProviderError(
                    f"Transport/timeout error calling {self._settings.llm_provider}: {exc}"
                )
                self._pacer.release()
                released = True
                if attempt >= self._max_retries:
                    break
                wait_s = min(3.0, 0.5 * (2**attempt)) * (0.7 + 0.3 * self._rng.random())
                if not budget.can_admit_retry(
                    wait_s + 3.0, mandatory=mandatory, operation_name=operation_name
                ):
                    break
                await self._pacer.sleep_fn(wait_s)
                continue
            finally:
                if not released:
                    self._pacer.release()

            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            retry_after_s = parse_reset_duration_s(resp_headers.get("retry-after"))

            if resp.status_code == 429:
                active_ledger.rate_limit_hits += 1
                restriction = self._pacer.observe_rate_limit_headers(
                    resp_headers,
                    retry_after_s=retry_after_s,
                    status_code=resp.status_code,
                    body_text=resp.text,
                )
                active_ledger.restriction_kind = restriction
                payload_retry_s, payload_scope = inspect_quota_payload(
                    resp.text, status_code=resp.status_code
                )
                effective_retry_s = retry_after_s if retry_after_s is not None else payload_retry_s
                if payload_scope == "daily_confirmed" or self._pacer.is_daily_exhausted():
                    self._pacer.mark_daily_exhausted(reset_in_s=effective_retry_s)
                    active_ledger.daily_quota_exhausted = True
                    active_ledger.restriction_kind = "daily_confirmed"
                    err_snippet = ""
                    try:
                        err_snippet = str(((resp.json() or {}).get("error") or {}).get("message") or "")[:160]
                    except ValueError:
                        err_snippet = ""
                    suffix = f": {err_snippet}" if err_snippet else ""
                    raise DailyQuotaExhaustedError(
                        f"{self._settings.llm_provider} daily quota exhausted (HTTP 429){suffix}"
                    )
                if effective_retry_s is not None and effective_retry_s > 0:
                    # Wait at least the server-requested delay so pacer cooldown clears in one sleep
                    wait_s = effective_retry_s * (1.0 + 0.15 * self._rng.random())
                else:
                    wait_s = min(4.0, 0.8 * (2**attempt)) * (0.85 + 0.3 * self._rng.random())
                last_exc = RateLimitError(
                    f"{self._settings.llm_provider} throttled (HTTP 429)",
                    retry_after_s=effective_retry_s,
                )
                if attempt >= self._max_retries:
                    break
                if resp_headers.get("x-should-retry", "").strip().lower() == "false":
                    break
                if not budget.can_admit_retry(
                    wait_s + 3.0, mandatory=mandatory, operation_name=operation_name
                ):
                    break
                await self._pacer.sleep_fn(wait_s)
                continue

            if resp.status_code in (500, 502, 503, 504):
                active_ledger.provider_errors += 1
                last_exc = LLMProviderError(
                    f"{self._settings.llm_provider} transient error HTTP {resp.status_code}"
                )
                if attempt >= self._max_retries:
                    break
                wait_s = min(3.0, 0.6 * (2**attempt)) * (0.7 + 0.3 * self._rng.random())
                if not budget.can_admit_retry(
                    wait_s + 3.0, mandatory=mandatory, operation_name=operation_name
                ):
                    break
                await self._pacer.sleep_fn(wait_s)
                continue

            if resp.status_code != 200:
                active_ledger.provider_errors += 1
                err_code = ""
                err_msg = ""
                try:
                    err_obj = (resp.json() or {}).get("error") or {}
                    if isinstance(err_obj, dict):
                        err_code = str(err_obj.get("code") or err_obj.get("status") or "")[:40]
                        err_msg = str(err_obj.get("message") or "")[:140]
                except ValueError:
                    pass
                # Groq strict json_schema validation misses (json_validate_failed) are retryable once
                if resp.status_code == 400 and err_code == "json_validate_failed":
                    active_ledger.record_missing_usage_failure()
                    last_exc = InvalidStructuredOutputError(
                        f"{self._settings.llm_provider} HTTP 400 json_validate_failed: {err_msg}"
                    )
                    if attempt < self._max_retries and budget.can_admit_retry(
                        3.0, mandatory=mandatory, operation_name=operation_name
                    ):
                        continue
                    break
                if _looks_like_schema_unsupported(resp.status_code, resp.text):
                    raise UnsupportedStructuredOutputError(
                        f"{self._settings.llm_provider}/{model_name} rejected strict JSON schema (HTTP {resp.status_code})"
                    )
                detail = f" ({err_code}: {err_msg})" if (err_code or err_msg) else ""
                raise LLMProviderError(
                    f"{self._settings.llm_provider} returned HTTP {resp.status_code}{detail}"
                )

            self._pacer.observe_rate_limit_headers(resp_headers)
            try:
                parsed = self._parse_provider_response(
                    resp.json(), model_name, latency_ms, resp_headers
                )
            except (ValueError, InvalidStructuredOutputError) as exc:
                active_ledger.provider_errors += 1
                active_ledger.record_missing_usage_failure()
                last_exc = InvalidStructuredOutputError(str(exc))
                if attempt >= self._max_retries:
                    break
                if resp_headers.get("x-should-retry", "").strip().lower() == "false":
                    break
                if not budget.can_admit_retry(
                    3.0, mandatory=mandatory, operation_name=operation_name
                ):
                    break
                continue

            active_ledger.record_success(parsed)
            self._pacer.record_usage(
                actual_tokens=parsed.usage.prompt_tokens + parsed.usage.completion_tokens,
                reserved_estimate=est_tokens,
            )
            return parsed, calls_made, retries

        if isinstance(last_exc, LLMProviderError):
            raise last_exc
        raise LLMProviderError(f"{self._settings.llm_provider} failed after {calls_made} attempt(s)")

    async def generate_structured(
        self,
        request: LLMRequest,
        *,
        budget: DeadlineBudget,
    ) -> LLMResponse:
        """Satisfy LLMProviderProtocol directly."""
        resp, _calls, _retries = await self.generate_structured_with_telemetry(
            request, budget=budget
        )
        return resp
