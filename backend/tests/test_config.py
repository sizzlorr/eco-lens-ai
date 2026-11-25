"""Unit tests for configuration normalization and production secret validation."""

import pytest

from app.core.config import Settings, normalize_psycopg_url, normalize_sqlalchemy_url


def test_normalize_sqlalchemy_url_remote_enforces_ssl() -> None:
    raw = "postgres://user:pass@ep-pooler.us-east-2.aws.neon.tech/neondb"
    normalized = normalize_sqlalchemy_url(raw)
    assert normalized.startswith("postgresql+psycopg://user:pass@ep-pooler")
    assert "sslmode=require" in normalized


def test_normalize_sqlalchemy_url_preserves_existing_params_and_local_host() -> None:
    local = "postgresql://postgres:postgres@localhost:5432/ecolens_dev"
    assert (
        normalize_sqlalchemy_url(local)
        == "postgresql+psycopg://postgres:postgres@localhost:5432/ecolens_dev"
    )

    remote = "postgresql://u:p@ep-direct.neon.tech/db?sslmode=verify-full&connect_timeout=5"
    normalized = normalize_sqlalchemy_url(remote)
    assert "sslmode=verify-full" in normalized
    assert "connect_timeout=5" in normalized


def test_normalize_psycopg_url_strips_sqlalchemy_driver() -> None:
    raw = "postgresql+psycopg://u:p@ep-direct.neon.tech/db"
    assert normalize_psycopg_url(raw) == "postgresql://u:p@ep-direct.neon.tech/db?sslmode=require"


def test_prod_rejects_default_or_short_secrets() -> None:
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings(
            app_env="prod",
            jwt_secret_key="CHANGE_ME_SHORT",
            ip_hash_salt="valid-custom-salt",
        )

    with pytest.raises(ValueError, match="IP_HASH_SALT"):
        Settings(
            app_env="prod",
            jwt_secret_key="a" * 32,
            ip_hash_salt="CHANGE_ME_SALT",
        )

    cfg = Settings(
        app_env="prod",
        jwt_secret_key="x" * 40,
        ip_hash_salt="custom-production-salt",
    )
    assert cfg.app_env == "prod"
