"""Model-independent LLM provider boundary and honest token usage types."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.deadline import DeadlineBudget


class LLMUsage(BaseModel):
    """Raw provider-reported or explicitly marked estimated usage per call."""

    model_config = ConfigDict(extra="forbid")

    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int | None = Field(default=None, ge=0)
    cached_tokens: int | None = Field(default=None, ge=0)
    tokens_estimated: bool = False


class LLMRequest(BaseModel):
    """Normalized structured completion request passed across providers."""

    model_config = ConfigDict(extra="forbid")

    system_prompt: str
    user_prompt: str
    json_schema: dict[str, Any]
    schema_name: str = "service_desk_extraction"
    model_override: str | None = None
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_output_tokens: int = Field(default=1200, ge=64, le=8192)


class LLMResponse(BaseModel):
    """Normalized provider response including rate-limit header observations."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    model: str
    raw_text: str
    parsed_json: dict[str, Any] | None = None
    usage: LLMUsage
    latency_ms: int = Field(default=0, ge=0)
    rate_limit_headers: dict[str, str] = Field(default_factory=dict)


class LLMProviderProtocol(Protocol):
    """Unified async interface implemented by Gemini, Groq, OpenRouter, and Ollama adapters."""

    async def generate_structured(
        self,
        request: LLMRequest,
        *,
        budget: DeadlineBudget,
    ) -> LLMResponse: ...
