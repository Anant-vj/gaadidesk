"""Application configuration strictly honoring the official environment contract."""

from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AllowedProvider = Literal["gemini", "groq", "openrouter", "ollama"]


def redact_database_url(url: str) -> str:
    """Mask embedded database password before logging or diagnostics."""
    if not url:
        return ""
    try:
        parsed = urlsplit(url)
        if parsed.password is None:
            return url
        host_part = parsed.hostname or ""
        if parsed.port is not None:
            host_part = f"{host_part}:{parsed.port}"
        user_part = parsed.username or ""
        netloc = f"{user_part}:***@{host_part}" if user_part else f"***@{host_part}"
        return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))
    except ValueError:
        return "<redacted_database_url>"


class Settings(BaseSettings):
    """Settings loaded from environment variables without requiring cloud infra for grading."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Official evaluation environment contract
    llm_provider: AllowedProvider = Field(default="gemini", alias="LLM_PROVIDER")
    llm_model: str = Field(default="gemini-3.5-flash-lite", alias="LLM_MODEL")
    llm_api_key: SecretStr = Field(default=SecretStr(""), alias="LLM_API_KEY")
    mock_tools_url: str = Field(default="http://mock-tools:8081", alias="MOCK_TOOLS_URL")

    # Optional same-provider verification model (defaults to llm_model when unset)
    llm_strong_model: str = Field(default="", alias="LLM_STRONG_MODEL")
    enable_secondary_verification: bool = Field(
        default=True, alias="ENABLE_SECONDARY_VERIFICATION"
    )
    ollama_host: str = Field(default="http://localhost:11434", alias="OLLAMA_HOST")

    # Initial deadline parameters (tunable, not assumed optimal)
    process_deadline_s: float = Field(default=112.0, gt=5.0, le=120.0, alias="PROCESS_DEADLINE_S")
    serialization_margin_s: float = Field(
        default=1.5, ge=0.2, le=15.0, alias="SERIALIZATION_MARGIN_S"
    )
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # Optional workspace persistence (disabled by default for stateless grading)
    workspace_enabled: bool = Field(default=False, alias="WORKSPACE_ENABLED")
    database_url: SecretStr = Field(default=SecretStr(""), alias="DATABASE_URL")

    # Optional demo isolation controls (disabled by default for grading)
    demo_mode: bool = Field(default=False, alias="DEMO_MODE")
    demo_allowed_origins: str = Field(
        default="http://localhost:3000", alias="DEMO_ALLOWED_ORIGINS"
    )

    @field_validator("llm_provider", mode="before")
    @classmethod
    def _normalize_provider(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("mock_tools_url", "ollama_host")
    @classmethod
    def _strip_trailing_slash(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("Service URL must use http:// or https://")
        return cleaned

    @property
    def effective_strong_model(self) -> str:
        """Return optional same-provider verification model or fall back to primary LLM_MODEL."""
        candidate = self.llm_strong_model.strip()
        return candidate if candidate else self.llm_model

    @property
    def is_llm_configured(self) -> bool:
        """Return True if LLM credentials are present (or local Ollama is selected)."""
        if self.llm_provider == "ollama":
            return bool(self.llm_model.strip())
        return bool(self.llm_api_key.get_secret_value().strip())

    @property
    def effective_database_url(self) -> str:
        """Return explicit DATABASE_URL or local SQLite path when workspace is enabled."""
        explicit = self.database_url.get_secret_value().strip()
        if explicit:
            return explicit
        return "sqlite:///./data/workspace.db"

    @property
    def allowed_origins_list(self) -> list[str]:
        """Parse comma-separated CORS origins cleanly."""
        return [o.strip() for o in self.demo_allowed_origins.split(",") if o.strip()]

    def safe_summary(self) -> dict[str, object]:
        """Return secret-safe configuration snapshot for readiness and telemetry."""
        return {
            "llm_provider": self.llm_provider,
            "llm_model": self.llm_model,
            "llm_strong_model": self.effective_strong_model,
            "llm_api_key_configured": self.is_llm_configured,
            "mock_tools_url": self.mock_tools_url,
            "process_deadline_s": self.process_deadline_s,
            "serialization_margin_s": self.serialization_margin_s,
            "workspace_enabled": self.workspace_enabled,
            "database_url": (
                redact_database_url(self.effective_database_url)
                if self.workspace_enabled
                else "disabled"
            ),
            "demo_mode": self.demo_mode,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached process settings."""
    return Settings()
