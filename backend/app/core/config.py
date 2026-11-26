"""Application settings and database URL normalization helpers."""

from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", ""})


def normalize_sqlalchemy_url(url: str) -> str:
    """Normalize a PostgreSQL URL to use psycopg3 and enforce SSL on remote hosts."""
    parsed = urlsplit(url.strip())
    scheme = parsed.scheme.lower()
    if scheme in {"postgres", "postgresql", "postgresql+asyncpg", "postgresql+psycopg"}:
        scheme = "postgresql+psycopg"

    host = (parsed.hostname or "").lower()
    query_params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if host not in _LOCAL_HOSTS and "sslmode" not in query_params:
        query_params["sslmode"] = "require"

    return urlunsplit(
        (scheme, parsed.netloc, parsed.path, urlencode(query_params), parsed.fragment)
    )


def normalize_psycopg_url(url: str) -> str:
    """Normalize a PostgreSQL URL to raw psycopg format (e.g. for AsyncPostgresSaver)."""
    parsed = urlsplit(url.strip())
    scheme = parsed.scheme.lower()
    if scheme in {"postgres", "postgresql", "postgresql+asyncpg", "postgresql+psycopg"}:
        scheme = "postgresql"

    host = (parsed.hostname or "").lower()
    query_params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if host not in _LOCAL_HOSTS and "sslmode" not in query_params:
        query_params["sslmode"] = "require"

    return urlunsplit(
        (scheme, parsed.netloc, parsed.path, urlencode(query_params), parsed.fragment)
    )


class Settings(BaseSettings):
    """Typed runtime settings loaded from environment variables / .env."""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_env: Literal["dev", "test", "prod"] = "dev"
    app_name: str = "EcoLensAI"
    log_level: str = "INFO"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    # NeonDB PostgreSQL
    database_url: str = Field(
        default="postgresql://postgres:postgres@localhost:5432/ecolens_dev",
        repr=False,
    )
    database_url_direct: str = Field(
        default="postgresql://postgres:postgres@localhost:5432/ecolens_dev",
        repr=False,
    )
    db_pool_min_size: int = 2
    db_pool_max_size: int = 10
    db_query_timeout_seconds: float = 5.0

    # Auth & Security
    jwt_secret_key: str = Field(
        default="dev-insecure-jwt-secret-key-change-me-32chars",
        repr=False,
    )
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    cookie_secure: bool = False
    allow_public_signup: bool = False
    ip_hash_salt: str = Field(
        default="dev-insecure-ip-hash-salt-change-me",
        repr=False,
    )

    # Dev Seed Accounts
    seed_admin_email: str = "admin@local.dev"
    seed_admin_password: str = Field(default="AdminDevPassword123!", repr=False)
    seed_user_email: str = "user@local.dev"
    seed_user_password: str = Field(default="UserDevPassword123!", repr=False)

    # Cloud LLMs & Embeddings
    gemini_api_key: str = Field(default="", repr=False)
    gemini_model: str = "gemini-3.6-flash"
    gemini_fallback_models: list[str] = Field(
        default_factory=lambda: ["gemini-3.5-flash", "gemini-3.5-flash-lite"]
    )
    gemini_embedding_model: str = "gemini-embedding-001"
    gemini_embedding_dim: int = 768
    openrouter_api_key: str = Field(default="", repr=False)
    openrouter_model: str = "google/gemini-3.8-flash"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    # Guardrails, Timeouts & Rate Limits
    max_chat_input_chars: int = 2000
    langgraph_recursion_limit: int = 10
    max_query_rewrites: int = 1
    llm_timeout_seconds: float = 30.0
    tool_timeout_seconds: float = 10.0
    rate_limit_chat: str = "15/minute"
    rate_limit_auth: str = "5/minute"

    # Local PDF Corpus
    pdf_storage_dir: str = "doc/pdf-storage"

    @model_validator(mode="after")
    def _validate_production_secrets(self) -> "Settings":
        if self.app_env == "prod":
            if self.jwt_secret_key.startswith(("CHANGE_ME", "dev-insecure")) or (
                len(self.jwt_secret_key) < 32
            ):
                raise ValueError(
                    "JWT_SECRET_KEY must be a secure >=32 char secret when APP_ENV=prod"
                )
            if self.ip_hash_salt.startswith(("CHANGE_ME", "dev-insecure")):
                raise ValueError("IP_HASH_SALT must be customized when APP_ENV=prod")
        return self

    @property
    def sqlalchemy_database_url(self) -> str:
        """Pooled database URL formatted for SQLAlchemy async + psycopg3."""
        return normalize_sqlalchemy_url(self.database_url)

    @property
    def sqlalchemy_direct_url(self) -> str:
        """Direct non-pooled URL formatted for Alembic migrations."""
        return normalize_sqlalchemy_url(self.database_url_direct)

    @property
    def psycopg_direct_url(self) -> str:
        """Direct non-pooled URL formatted for raw psycopg3 / AsyncPostgresSaver."""
        return normalize_psycopg_url(self.database_url_direct)


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
