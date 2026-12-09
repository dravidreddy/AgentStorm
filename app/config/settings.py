"""Application environment and runtime settings."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigurationError(RuntimeError):
    """Raised when required configuration or credentials are missing or invalid."""


class AppEnv(StrEnum):
    """Supported execution environments."""

    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class Settings(BaseSettings):
    """Environment-backed application configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: AppEnv = AppEnv.DEVELOPMENT
    app_timezone: str = "Asia/Kolkata"
    log_level: str = "INFO"

    database_url: SecretStr | None = None
    db_pool_min_size: int = Field(default=1, ge=1, le=20)
    db_pool_max_size: int = Field(default=5, ge=1, le=50)
    db_command_timeout_seconds: float = Field(default=30.0, gt=0)
    db_statement_cache_size: int | None = Field(default=None, ge=0)

    user_email: str | None = None
    github_token: SecretStr | None = None
    huggingface_token: SecretStr | None = None
    llm_provider: str = "gemini"
    llm_model: str = "gemini-3.5-flash-lite"
    llm_api_key: SecretStr | None = None
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    llm_thinking_budget: int = Field(default=0, ge=0, le=8192)
    resend_api_key: SecretStr | None = None
    email_from: str | None = None
    email_max_retries: int = Field(default=2, ge=0, le=5)
    http_timeout_seconds: float = Field(default=20.0, gt=0)
    interests_config_path: Path | None = None
    sources_config_path: Path = Path("app/config/sources.yaml")
    scoring_config_path: Path = Path("app/config/scoring.yaml")

    max_daily_items: int = Field(default=10, ge=1, le=50)
    max_research_items: int = Field(default=20, ge=1, le=100)
    max_daily_cost_usd: float = Field(default=0.10, ge=0.0)

    @field_validator(
        "database_url",
        "github_token",
        "huggingface_token",
        "llm_api_key",
        "resend_api_key",
        mode="before",
    )
    @classmethod
    def _empty_secret_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("llm_provider", mode="before")
    @classmethod
    def _default_llm_provider(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return "gemini"
        return value

    @field_validator("llm_model", mode="before")
    @classmethod
    def _default_llm_model(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return "gemini-3.5-flash-lite"
        return value

    @field_validator("user_email", "email_from", "interests_config_path", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("app_timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Invalid IANA timezone: {value}") from exc
        return value

    def get_database_url(self) -> str:
        """Return the configured PostgreSQL URL or raise ConfigurationError."""
        if self.database_url is None or not self.database_url.get_secret_value().strip():
            raise ConfigurationError(
                "DATABASE_URL is not configured. Add your Supabase PostgreSQL connection string "
                "to .env or environment variables."
            )
        url = self.database_url.get_secret_value().strip()
        if not url.startswith(("postgresql://", "postgres://")):
            raise ConfigurationError(
                "DATABASE_URL must start with 'postgresql://' or 'postgres://'."
            )
        parsed = urlsplit(url)
        if parsed.netloc.count("@") > 1:
            raise ConfigurationError(
                "DATABASE_URL contains an unencoded '@' in credentials; "
                "URL-encode '@' as '%40'."
            )
        return url

    def effective_statement_cache_size(self) -> int:
        """Disable statement cache automatically when using a Supabase pooler."""
        if self.db_statement_cache_size is not None:
            return self.db_statement_cache_size
        if self.database_url is None:
            return 1024
        parsed = urlsplit(self.database_url.get_secret_value())
        host = (parsed.hostname or "").lower()
        if parsed.port == 6543 or "pooler" in host:
            return 0
        return 1024

    def resolve_interests_path(self) -> Path:
        """Prefer explicit override or gitignored local profile over starter YAML."""
        if self.interests_config_path is not None:
            return self.interests_config_path
        local_override = Path("app/config/interests.local.yaml")
        if local_override.exists():
            return local_override
        return Path("app/config/interests.yaml")

    def get_github_token(self) -> str | None:
        """Return the optional GitHub token string if configured."""
        if self.github_token is None:
            return None
        token = self.github_token.get_secret_value().strip()
        return token or None

    def get_huggingface_token(self) -> str | None:
        """Return the optional Hugging Face token string if configured."""
        if self.huggingface_token is None:
            return None
        token = self.huggingface_token.get_secret_value().strip()
        return token or None

    def get_llm_api_key(self) -> str:
        """Return the configured LLM API key or raise ConfigurationError."""
        if self.llm_api_key is None or not self.llm_api_key.get_secret_value().strip():
            raise ConfigurationError(
                "LLM_API_KEY is not configured. Add your Gemini API key to .env or secrets."
            )
        return self.llm_api_key.get_secret_value().strip()

    def get_resend_api_key(self) -> str:
        """Return the configured Resend API key or raise ConfigurationError."""
        if self.resend_api_key is None or not self.resend_api_key.get_secret_value().strip():
            raise ConfigurationError(
                "RESEND_API_KEY is not configured. Add your Resend API key to .env or secrets."
            )
        return self.resend_api_key.get_secret_value().strip()

    def get_email_from(self) -> str:
        """Return the verified sender address or raise ConfigurationError."""
        if not self.email_from or not self.email_from.strip():
            raise ConfigurationError(
                "EMAIL_FROM is not configured. Set a verified Resend sender address in .env."
            )
        return self.email_from.strip()

    def secrets_to_redact(self) -> list[str]:
        """Collect configured secret values for log scrubbing."""
        secrets: list[str] = []
        for secret in (
            self.database_url,
            self.github_token,
            self.huggingface_token,
            self.llm_api_key,
            self.resend_api_key,
        ):
            if secret is not None:
                raw = secret.get_secret_value().strip()
                if raw:
                    secrets.append(raw)
        return secrets
