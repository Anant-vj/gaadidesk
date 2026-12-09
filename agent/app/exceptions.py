"""Shared domain and infrastructure exceptions for the Service Desk Agent."""


class AgentError(Exception):
    """Base exception for agent errors."""


class ConfigurationError(AgentError):
    """Raised when application configuration is invalid for the requested operation."""


class DeadlineExceededError(AgentError):
    """Raised when an operation cannot fit within the remaining monotonic deadline."""


class MockToolsError(AgentError):
    """Base error for mock-tools HTTP interactions."""


class MockToolsUnavailableError(MockToolsError):
    """Raised when mock-tools fails with transient 5xx or transport failure."""


class MockToolsConflictError(MockToolsError):
    """Raised when mock-tools returns HTTP 409 slot_full."""


class LLMProviderError(AgentError):
    """Base error for external/local LLM provider failures."""


class RateLimitError(LLMProviderError):
    """Raised on transient HTTP 429 RPM/TPM rate limiting."""

    def __init__(self, message: str, retry_after_s: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class DailyQuotaExhaustedError(LLMProviderError):
    """Raised when a provider daily quota (RPD/TPD) is exhausted."""


class UnsupportedStructuredOutputError(LLMProviderError):
    """Raised when a configured provider/model does not support requested strict schema."""


class InvalidStructuredOutputError(LLMProviderError):
    """Raised when provider output fails strict JSON or internal schema validation."""


class WorkspacePersistenceError(AgentError):
    """Raised when optional workspace database operations fail."""


class EngineNotImplementedError(AgentError):
    """Raised when POST /process is invoked before Milestone 2 engine integration."""
