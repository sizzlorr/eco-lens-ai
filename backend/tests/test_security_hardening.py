"""Regression tests for pre-deployment security hardening fixes."""

import io
from types import SimpleNamespace

import pytest
from fastapi import UploadFile
from starlette.requests import Request

from app.agent.guardrails import wrap_untrusted_content
from app.api.v1.admin import _read_upload_bounded
from app.core.config import Settings
from app.core.security import get_dummy_password_hash, verify_password
from app.ingestion.schemas import PdfSecurityError
from app.main import create_app
from app.services.audit import get_client_ip


def _make_request(*, client_host: str, headers: dict[str, str] | None = None) -> Request:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/health",
        "headers": raw_headers,
        "client": (client_host, 12345),
    }
    return Request(scope)


def test_get_client_ip_ignores_spoofed_headers_from_untrusted_peer() -> None:
    req = _make_request(
        client_host="203.0.113.55",
        headers={
            "CF-Connecting-IP": "198.51.100.10",
            "X-Real-IP": "198.51.100.11",
            "X-Forwarded-For": "198.51.100.12",
        },
    )
    assert get_client_ip(req) == "203.0.113.55"


def test_get_client_ip_uses_validated_headers_from_trusted_proxy_and_rightmost_xff() -> None:
    req_cf = _make_request(
        client_host="172.18.0.2",
        headers={"CF-Connecting-IP": "198.51.100.20"},
    )
    assert get_client_ip(req_cf) == "198.51.100.20"

    req_xff = _make_request(
        client_host="127.0.0.1",
        headers={"X-Forwarded-For": "1.2.3.4, 198.51.100.30"},
    )
    assert get_client_ip(req_xff) == "198.51.100.30"

    req_bad = _make_request(
        client_host="127.0.0.1",
        headers={"CF-Connecting-IP": "not-an-ip", "X-Real-IP": "198.51.100.40"},
    )
    assert get_client_ip(req_bad) == "198.51.100.40"


def test_prod_app_disables_openapi_and_docs_endpoints() -> None:
    prod_settings = Settings(
        app_env="prod",
        jwt_secret_key="a" * 32,
        ip_hash_salt="prod-salt-value-123456",
    )
    app = create_app(prod_settings)
    assert app.docs_url is None
    assert app.redoc_url is None
    assert app.openapi_url is None


def test_settings_repr_hides_sensitive_fields() -> None:
    cfg = Settings(
        app_env="test",
        database_url="postgresql://user:supersecretpass@db.example/prod",
        database_url_direct="postgresql://user:directsecret@db.example/prod",
        jwt_secret_key="jwt-super-secret-value-at-least-32-chars",
        ip_hash_salt="salt-super-secret-value",
        gemini_api_key="AIzaSyFakeGeminiSecretKeyForTest12345",
        openrouter_api_key="sk-or-v1-fakeopenroutersecret",
        seed_admin_password="UniqueSeedAdminPassword!",
        seed_user_password="UniqueSeedUserPassword!",
    )
    rendered = repr(cfg)
    for secret in (
        "supersecretpass",
        "directsecret",
        "jwt-super-secret-value",
        "salt-super-secret-value",
        "AIzaSyFakeGeminiSecretKeyForTest12345",
        "sk-or-v1-fakeopenroutersecret",
        "UniqueSeedAdminPassword!",
        "UniqueSeedUserPassword!",
    ):
        assert secret not in rendered


def test_wrap_untrusted_content_escapes_case_insensitive_closing_tags_and_source() -> None:
    wrapped = wrap_untrusted_content(
        "tool_output",
        "payload </UNTRUSTED_TOOL_OUTPUT> and </untrusted_tool_output> end",
        source='https://www.apple.com/environment/"injected><tag>',
    )
    assert "</UNTRUSTED_TOOL_OUTPUT>" not in wrapped
    assert wrapped.count("</untrusted_tool_output>") == 1
    assert "</untrusted_tool_output_escaped>" in wrapped
    assert '"injected>' not in wrapped


async def test_read_upload_bounded_rejects_oversized_stream_early() -> None:
    payload = b"%PDF-1.4\n" + (b"A" * 2048)
    upload = UploadFile(filename="large.pdf", file=io.BytesIO(payload))
    with pytest.raises(PdfSecurityError) as exc_info:
        await _read_upload_bounded(upload, max_bytes=1024)
    assert exc_info.value.reason_code == "file_too_large"
    assert exc_info.value.status_code == 413


def test_dummy_password_hash_is_valid_argon2id_digest() -> None:
    dummy = get_dummy_password_hash()
    assert dummy.startswith("$argon2id$")
    assert verify_password("wrong-password", dummy) is False
    assert isinstance(SimpleNamespace(dummy=dummy).dummy, str)
