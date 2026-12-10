"""Deployment configuration for this service only."""

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class DemoConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GAADIDESK_", extra="ignore")

    broker_secret: SecretStr = SecretStr("")
    database_url: SecretStr = SecretStr("sqlite:///./data/gaadidesk.db")
    gemini_key: SecretStr = SecretStr("")
    provider_request_cap: int = Field(default=0, ge=0, le=500)
    secure_cookie: bool = True
    max_sessions: int = Field(default=20, ge=1, le=50)
    version: str = "demo-v1"

    @model_validator(mode="after")
    def provider_configuration(self) -> "DemoConfig":
        if self.provider_request_cap and not self.gemini_key.get_secret_value().strip():
            raise ValueError("A dedicated demo credential is required for live processing")
        return self

    @property
    def live(self) -> bool:
        return bool(self.provider_request_cap and self.gemini_key.get_secret_value().strip())
