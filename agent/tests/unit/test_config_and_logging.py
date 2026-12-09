"""Tests for official configuration loading and secret-safe structured logging."""

from __future__ import annotations

import json
import logging

import pytest
from pydantic import ValidationError

from app.config import Settings, redact_database_url
from app.logging import SecretRedactionFilter, StructuredJsonFormatter, scrub_secrets


def test_settings_supports_official_env_vars_without_cloud_db(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "GROQ")
    monkeypatch.setenv("LLM_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("LLM_API_KEY", "gsk_test_secret_1234567890")
    monkeypatch.setenv("MOCK_TOOLS_URL", "http://localhost:8081/")
    monkeypatch.delenv("LLM_STRONG_MODEL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("WORKSPACE_ENABLED", raising=False)

    cfg = Settings(_env_file=None)
    assert cfg.llm_provider == "groq"
    assert cfg.llm_model == "openai/gpt-oss-120b"
    assert cfg.effective_strong_model == "openai/gpt-oss-120b"
    assert cfg.mock_tools_url == "http://localhost:8081"
    assert cfg.is_llm_configured is True
    assert cfg.workspace_enabled is False

    summary = cfg.safe_summary()
    assert "gsk_test_secret" not in json.dumps(summary)
    assert summary["database_url"] == "disabled"


def test_settings_allows_offline_unkeyed_startup_and_validates_url() -> None:
    cfg = Settings(_env_file=None, LLM_API_KEY="", LLM_PROVIDER="gemini")
    assert cfg.is_llm_configured is False
    assert cfg.effective_database_url == "sqlite:///./data/workspace.db"

    with pytest.raises(ValidationError):
        Settings(_env_file=None, MOCK_TOOLS_URL="ftp://invalid-scheme")


def test_settings_defaults_to_verified_grading_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_STRONG_MODEL", raising=False)
    monkeypatch.delenv("ENABLE_SECONDARY_VERIFICATION", raising=False)

    cfg = Settings(_env_file=None)
    assert cfg.llm_provider == "gemini"
    assert cfg.llm_model == "gemini-3.5-flash-lite"
    assert cfg.effective_strong_model == "gemini-3.5-flash-lite"
    assert cfg.enable_secondary_verification is True


def test_database_url_redaction() -> None:
    raw = "postgresql+psycopg://trackaroo:superSecretPass99@ep-cool.neon.tech:5432/neondb?sslmode=require"
    redacted = redact_database_url(raw)
    assert "superSecretPass99" not in redacted
    assert "trackaroo:***@ep-cool.neon.tech:5432/neondb" in redacted


def test_secret_redaction_filter_scrubs_logs_and_context() -> None:
    secret = "my_custom_api_key_xyz987"
    filt = SecretRedactionFilter(explicit_secrets=[secret])
    formatter = StructuredJsonFormatter()

    record = logging.LogRecord(
        name="trackaroo_agent",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Calling Gemini with Authorization Bearer AIzaSyDummyKeyValue1234567890123 and key %s",
        args=(secret,),
        exc_info=None,
    )
    record.extra_data = {
        "db": "postgresql://user:dbpass99@localhost:5432/db",
        "token": "gsk_secretTokenValue1234567890",
        "safe": "thread_D001",
    }
    assert filt.filter(record) is True
    formatted = formatter.format(record)
    assert secret not in formatted
    assert "AIzaSyDummy" not in formatted
    assert "dbpass99" not in formatted
    assert "gsk_secret" not in formatted
    assert "thread_D001" in formatted
    assert "***REDACTED***" in scrub_secrets("api_key=abc12345")
