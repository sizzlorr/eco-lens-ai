"""Unit tests verifying structlog redaction of secrets, headers, cookies, and DSNs."""

from app.core.logging import redact_sensitive_data


def test_redact_sensitive_keys_recursively() -> None:
    event = {
        "event": "auth_attempt",
        "password": "SuperSecretPassword!",
        "authorization": "Bearer abc.def.ghi",
        "headers": {
            "cookie": "refresh_token=xyz",
            "x-request-id": "req-123",
        },
        "nested": [{"api_key": "secret-val", "model": "iPhone 16"}],
    }

    redacted = redact_sensitive_data(None, "info", dict(event))

    assert redacted["password"] == "[REDACTED]"
    assert redacted["authorization"] == "[REDACTED]"
    assert redacted["headers"]["cookie"] == "[REDACTED]"
    assert redacted["headers"]["x-request-id"] == "req-123"
    assert redacted["nested"][0]["api_key"] == "[REDACTED]"
    assert redacted["nested"][0]["model"] == "iPhone 16"


def test_redact_sensitive_patterns_inside_strings() -> None:
    dsn = "postgresql+psycopg://neondb_owner:npg_SecretPass123@ep-cool.neon.tech/neondb?sslmode=require"
    gemini_key = "AIzaSyDummySecretKey1234567890abcd"
    openrouter_key = "sk-or-v1-1234567890abcdef123456"
    jwt_token = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyLTEyMyJ9.signaturepart123"

    event = {
        "event": "error",
        "detail": (
            f"Auth failed header=Bearer mytoken123 dsn={dsn} "
            f"g={gemini_key} o={openrouter_key} jwt={jwt_token}"
        ),
    }

    redacted = redact_sensitive_data(None, "error", dict(event))
    text = redacted["detail"]

    assert "npg_SecretPass123" not in text
    assert "mytoken123" not in text
    assert gemini_key not in text
    assert openrouter_key not in text
    assert jwt_token not in text
    assert "Bearer [REDACTED]" in text
    assert "postgresql://[REDACTED]@ep-cool.neon.tech/neondb" in text
    assert "[REDACTED_GEMINI_KEY]" in text
    assert "[REDACTED_OPENROUTER_KEY]" in text
    assert "[REDACTED_JWT]" in text
